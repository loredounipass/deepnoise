"""
AI ASR UI Controller - service bridge, user intent & lifecycle.

Owns the :class:`TranscriptionService`, translates user intent (clicks, language
selection, toggle presses) into service calls, drains service events once per
render frame, and manages controller lifecycle. Split verbatim out of the
original ``controller`` module; recombined with the editor & view mixins by
``controller.AsrControllerMixin``.
"""

from collections import deque
import time

import dearpygui.dearpygui as dpg

from ..textutils.dictation_merge import merge_shared_overlap
from ..domain.languages import ENGLISH, SPANISH, get_language, language_name
from ..domain.models import RecordingState
from ..services.transcription_service import (
    EVENT_ERROR,
    EVENT_MIC_ENABLED,
    EVENT_STATE,
    EVENT_STREAM_TRANSCRIPT,
    EVENT_TRANSCRIPT,
    TranscriptionService,
)
from ..textutils.text_wrap import apply_wrapped_edit

from ..asr_constants import (
    _asr_log,
    _FOOTER_IDLE_TEXT,
    _STATUS_ERROR,
    _STATUS_NEUTRAL,
    _STATUS_RECORDING,
    _STATUS_READY,
    _STATUS_TRANSCRIBING,
)


class AsrServiceMixin:
    """Service ownership, user intent handlers, render-thread polling, and lifecycle."""

    # --- initialization ----------------------------------------------------

    def _init_asr_controller(self):
        """Creates the transcription service, language pair, and editor state."""
        self._asr_service = TranscriptionService(log_fn=_asr_log)
        self._lang_source = ENGLISH.code
        self._lang_target = SPANISH.code
        self._asr_service.set_language(self._lang_source)
        self._switch_on = False
        self._asr_service.set_mic_enabled(False)

        self._transcript_raw_text = ""
        self._transcript_wrapped_text = ""
        self._transcript_wrap_map = [0]
        self._editor_focused = False
        self._editor_dragging = False
        self._caret_raw = 0
        self._sel_anchor_raw = 0
        self._blink_epoch = time.perf_counter()
        self._editor_input_queue = deque()
        self._last_sel_signature = None
        self._pending_scroll_to_caret = False
        self._stream_had_utterance = False
        self._last_stream_elapsed_ms = 0
        self._asr_last_error_text = ""
        self._last_transcript_elapsed_ms = 0
        # Streaming "typewriter" reveal: newly transcribed text is typed in
        # gradually (like a live stream) instead of popping in all at once.
        self._displayed_wrapped_len = 0
        self._stream_reveal_active = False
        self._stream_reveal_now = 0
        self._stream_reveal_target = 0
        self._stream_reveal_t = 0.0
        self._stream_reveal_cps = 90.0  # characters/second of the typing effect
        _asr_log("controller initialized (toggle=off, language=en)")

    # --- user intent handlers (invoked from dpg callbacks on the UI thread) -

    def on_asr_switch_clicked(self, *args):
        """Toggles microphone arming via the capsule switch."""
        wanted = not self._switch_on
        self._asr_last_error_text = ""
        self._asr_service.set_mic_enabled(wanted)
        # Reflect the actual arming result (arm can fail if no microphone).
        self._switch_on = self._asr_service.mic_enabled
        self._render_switch()
        self._render_mic_state()
        if not self._switch_on:
            self._set_footer_status("Microphone disabled", _STATUS_NEUTRAL)
        else:
            self._set_footer_status("Microphone on — click the mic icon to record", _STATUS_NEUTRAL)

    def on_asr_mic_clicked(self, *args):
        """Starts or stops a recording session. Never records automatically."""
        service = self._asr_service
        state = service.state
        if state == RecordingState.RECORDING:
            service.stop_recording()
        elif state in (RecordingState.IDLE, RecordingState.TRANSCRIBING):
            if not service.mic_enabled:
                self._set_footer_status("Enable the microphone toggle first", _STATUS_ERROR)
                return
            # While old chunks are still transcribing, the mic remains usable:
            # clicking starts a fresh recording without waiting for them.
            service.start_recording()

    def on_asr_input_changed(self, sender=None, app_data=None):
        """Applies programmatic/external text changes and updates word wrapping."""
        if not dpg.does_item_exist("asr_transcript_view"):
            return
        text = app_data if isinstance(app_data, str) else (dpg.get_value("asr_transcript_view") or "")
        raw_text = apply_wrapped_edit(
            self._transcript_raw_text,
            self._transcript_wrapped_text,
            self._transcript_wrap_map,
            text,
        )
        self._set_transcript_raw(raw_text, caret_raw=len(raw_text), scroll_to_caret=True)

    def on_asr_clear_clicked(self, sender=None, app_data=None):
        """Clears all text from the left transcript box and restores placeholder."""
        self._set_transcript_raw("", caret_raw=0, scroll_to_caret=True)
        self.set_translation_text("")
        self._stream_had_utterance = False
        self._last_stream_elapsed_ms = 0
        self._asr_last_error_text = ""
        self._last_transcript_elapsed_ms = 0
        state = self._asr_service.state
        if state == RecordingState.RECORDING:
            self._set_footer_status(
                "Recording… click the mic to stop", _STATUS_RECORDING
            )
        elif state == RecordingState.TRANSCRIBING:
            self._set_footer_status(
                "Transcribing with Whisper… click the mic to record again",
                _STATUS_TRANSCRIBING,
            )
        else:
            self._set_footer_status(_FOOTER_IDLE_TEXT, _STATUS_NEUTRAL)

    def on_asr_lang_source_clicked(self, *args):
        """The left language button: re-affirms it as the active language."""
        self._set_active_language(self._lang_source)

    def on_asr_lang_target_clicked(self, *args):
        """The right language button: promotes it to the active language."""
        self._swap_languages()

    def on_asr_lang_swap_clicked(self, *args):
        """The swap button: exchanges source and target languages."""
        self._swap_languages()

    def _swap_languages(self):
        self._lang_source, self._lang_target = self._lang_target, self._lang_source
        self._set_active_language(self._lang_source)

    def _set_active_language(self, code: str):
        code = get_language(code).code
        self._lang_source = code
        if self._lang_target == code:
            self._lang_target = SPANISH.code if code == ENGLISH.code else ENGLISH.code
        self._asr_service.set_language(code)
        self._asr_last_error_text = ""
        self._render_language_buttons()
        self._set_footer_status(f"Whisper: {language_name(code)}", _STATUS_NEUTRAL)

    # --- render-thread polling ---------------------------------------------

    def _asr_poll(self):
        """Drains service events & editor interactions once per render frame."""
        service = getattr(self, "_asr_service", None)
        if service is None:
            return
        for kind, payload in service.drain_events():
            if kind == EVENT_STATE:
                self._on_state_event(payload)
            elif kind == EVENT_TRANSCRIPT:
                self._on_transcript_event(payload)
            elif kind == EVENT_STREAM_TRANSCRIPT:
                self._on_stream_transcript(payload)
            elif kind == EVENT_ERROR:
                message = str(payload)
                if self._asr_service.state == RecordingState.RECORDING:
                    # Never hide the active recording cue because an older
                    # background chunk failed or had no speech.
                    self._set_footer_status(
                        f"Recording… ({message})", _STATUS_ERROR
                    )
                    self._render_mic_state()
                else:
                    self._set_footer_status(message, _STATUS_ERROR)
            elif kind == EVENT_MIC_ENABLED:
                self._switch_on = bool(payload)
                self._render_switch()
                self._render_mic_state()

        self._poll_editor_mouse()
        self._drain_editor_input_queue()
        self._advance_stream_reveal()
        if getattr(self, "_pending_scroll_to_caret", False):
            self._pending_scroll_to_caret = False
            self._ensure_caret_visible()
        self._render_editor_caret_and_selection()

    def _on_state_event(self, state):
        self._render_mic_state()
        if state == RecordingState.RECORDING:
            self._stream_had_utterance = False
            self._last_stream_elapsed_ms = 0
            self._set_footer_status("Recording… click the mic to stop", _STATUS_RECORDING)
        elif state == RecordingState.TRANSCRIBING:
            self._set_footer_status(
                "Transcribing with Whisper… click the mic to record again",
                _STATUS_TRANSCRIBING,
            )
        else:
            if getattr(self, "_stream_had_utterance", False):
                elapsed_ms = int(getattr(self, "_last_stream_elapsed_ms", 0) or 0)
                self._stream_had_utterance = False
                if elapsed_ms > 0:
                    self._render_latency(elapsed_ms)
                    self._set_footer_status(
                        f"Transcript ready • {elapsed_ms} ms", _STATUS_READY
                    )
                    return
                self._set_footer_status("Transcript ready", _STATUS_READY)
                return
            self._set_footer_status(_FOOTER_IDLE_TEXT, _STATUS_NEUTRAL)

    def _on_transcript_event(self, result):
        _asr_log(f"transcript event received ({result.elapsed_ms} ms, lang={result.language})")
        text = (result.text or "").strip()
        if not text:
            return

        max_chars = self._asr_service.config.max_transcript_chars
        current = (self._transcript_raw_text or "").strip()
        # Join with a single space (not a newline) so successive transcriptions
        # flow as continuous prose: the second phrase keeps filling the current
        # line and only wraps to a new one when it reaches the box width. A "\n"
        # here would force every new transcription onto its own line below.
        combined = f"{current} {text}" if current else text
        combined = combined[-max_chars:]

        self._set_transcript_raw(combined, caret_raw=len(combined), scroll_to_caret=True)
        self._render_latency(result.elapsed_ms)
        self._last_transcript_elapsed_ms = result.elapsed_ms
        if self._asr_service.state == RecordingState.RECORDING:
            # A background batch finished while a new recording is running.
            self._set_footer_status(
                f"Recording… transcript ready • {result.elapsed_ms} ms",
                _STATUS_RECORDING,
            )
        else:
            self._set_footer_status(f"Transcript ready • {result.elapsed_ms} ms", _STATUS_READY)

    def _on_stream_transcript(self, text):
        """Appends one live streaming utterance to the transcript as it arrives.

        Each chunk is transcribed independently, so a word can straddle a chunk
        boundary and come back repeated at the start of the next chunk. Rather
        than blind concatenation, the whole-word overlap between the tail of the
        existing transcript and the head of the new chunk is merged
        (:func:`~.textutils.dictation_merge.merge_shared_overlap`). Coincidental
        single-letter matches ("...me parece" + "excelente") and
        punctuation-delimited repeats ("no, no") are preserved.
        """
        # Read latency metadata before stripping (strip() returns a plain str).
        # The service attaches it per event, so concurrent recording sessions
        # cannot make the UI pair this text with another session's history.
        elapsed_ms = int(getattr(text, "elapsed_ms", 0) or 0)
        text = (text or "").strip()
        if not text:
            return
        self._stream_had_utterance = True
        max_chars = self._asr_service.config.max_transcript_chars
        current = (self._transcript_raw_text or "").strip()
        if current:
            combined = merge_shared_overlap(current, text)
        else:
            combined = text
        combined = combined[-max_chars:]
        self._set_transcript_raw(
            combined, caret_raw=len(combined), scroll_to_caret=True, animate=True
        )
        if elapsed_ms <= 0:
            # Fallback for plain-str payloads (older callers/tests): best effort
            # from the shared history.
            history = self._asr_service.history
            last = history[-1] if history else None
            elapsed_ms = int(getattr(last, "elapsed_ms", 0) or 0) if last is not None else 0
        self._last_stream_elapsed_ms = elapsed_ms
        self._last_transcript_elapsed_ms = elapsed_ms
        if elapsed_ms > 0:
            self._render_latency(elapsed_ms)
        state = self._asr_service.state
        if state == RecordingState.RECORDING:
            if elapsed_ms > 0:
                self._set_footer_status(
                    f"Recording… live transcript ready • {elapsed_ms} ms",
                    _STATUS_RECORDING,
                )
            else:
                self._set_footer_status(
                    "Recording… live transcript updated", _STATUS_RECORDING
                )
        elif state == RecordingState.TRANSCRIBING:
            if elapsed_ms > 0:
                self._set_footer_status(
                    f"Transcript updated • {elapsed_ms} ms — still transcribing…",
                    _STATUS_READY,
                )
            else:
                self._set_footer_status(
                    "Transcript updated — still transcribing…", _STATUS_READY
                )
        else:
            if elapsed_ms > 0:
                self._set_footer_status(
                    f"Transcript ready • {elapsed_ms} ms", _STATUS_READY
                )
            else:
                self._set_footer_status("Transcript ready", _STATUS_READY)

    # --- lifecycle ----------------------------------------------------------

    def _asr_sync_initial_ui(self):
        """Applies the initial controller state to the freshly built UI."""
        self._render_switch()
        self._render_mic_state()
        self._render_language_buttons()
        self._render_counter(0)

    def _asr_shutdown(self):
        """Releases capture resources when the window closes."""
        service = getattr(self, "_asr_service", None)
        if service is not None:
            try:
                service.shutdown()
            except Exception:
                pass
