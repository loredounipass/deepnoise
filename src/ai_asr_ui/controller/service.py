"""
AI ASR UI Controller - service bridge, user intent & lifecycle.

Owns the :class:`TranscriptionService`, translates user intent (clicks, language
selection, toggle presses) into service calls, drains service events once per
render frame, and manages controller lifecycle. Split verbatim out of the
original ``controller`` module; recombined with the editor & view mixins by
``controller.AsrControllerMixin``.
"""

from collections import deque
import threading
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
    _ASR_DOT_LIVE,
    _ASR_DOT_STANDBY,
    _FOOTER_IDLE_TEXT,
    _STATUS_ERROR,
    _STATUS_NEUTRAL,
    _STATUS_RECORDING,
    _STATUS_READY,
    _STATUS_TRANSCRIBING,
    _WS_DOT_DOWN,
    _WS_DOT_OK,
)


class AsrServiceMixin:
    """Service ownership, user intent handlers, render-thread polling, and lifecycle."""

    # CREATES THE TRANSCRIPTION SERVICE, LANGUAGE PAIR, AND EDITOR STATE.
    def _init_asr_controller(self):
        self._asr_service = TranscriptionService(log_fn=_asr_log)
        self._lang_source = ENGLISH.code
        self._lang_target = SPANISH.code
        self._asr_service.set_language(self._lang_source)
        self._switch_on = False
        self._asr_arming = False
        self._asr_starting = False
        self._asr_stopping = False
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
        self._displayed_wrapped_len = 0
        self._stream_reveal_active = False
        self._stream_reveal_now = 0
        self._stream_reveal_target = 0
        self._stream_reveal_t = 0.0
        self._stream_reveal_cps = 90.0
        self._last_queue_depth = 0
        self._last_badge_sig = None
        self._last_transport_mode = None
        _asr_log("controller initialized (toggle=off, language=en)")


    # TOGGLES MICROPHONE ARMING VIA THE CAPSULE SWITCH.
    # Arming opens the capture stream (probe + WASAPI open), which can block
    # for hundreds of ms, so it runs on a worker thread: the switch flips
    # instantly and the EVENT_MIC_ENABLED / EVENT_ERROR events drained by
    # _asr_poll correct the visual state if the service rejects it.
    def on_asr_switch_clicked(self, *args):
        if getattr(self, "_asr_arming", False):
            return
        wanted = not self._switch_on
        self._asr_last_error_text = ""
        self._switch_on = wanted
        self._render_switch()
        self._render_mic_state()
        if wanted:
            self._set_footer_status("Enabling microphone…", _STATUS_NEUTRAL)
        else:
            self._set_footer_status("Microphone disabled", _STATUS_NEUTRAL)

        self._asr_arming = True

        def _arm_worker():
            try:
                self._asr_service.set_mic_enabled(wanted)
            except Exception:
                pass
            finally:
                self._asr_arming = False

        threading.Thread(target=_arm_worker, daemon=True, name="asr-mic-arm").start()


    # STARTS OR STOPS A RECORDING SESSION. NEVER RECORDS AUTOMATICALLY.
    # Both directions run on worker threads: starting stalls on the WS/HTTP
    # connect (up to the 10 s connect timeout when the backend is
    # unreachable) and batch stopping encodes the whole recording's WAV —
    # either would freeze the render thread. The guards make repeat clicks
    # no-ops until the in-flight direction finishes; the service's state
    # events (RECORDING/TRANSCRIBING/IDLE) drive the UI when it catches up.
    def on_asr_mic_clicked(self, *args):
        service = self._asr_service
        state = service.state
        if state == RecordingState.RECORDING:
            if getattr(self, "_asr_stopping", False):
                return
            self._asr_stopping = True
            self._set_footer_status("Stopping recording…", _STATUS_NEUTRAL)

            def _stop_worker():
                try:
                    service.stop_recording()
                except Exception:
                    pass
                finally:
                    self._asr_stopping = False

            threading.Thread(
                target=_stop_worker, daemon=True, name="asr-rec-stop"
            ).start()
        elif state in (RecordingState.IDLE, RecordingState.TRANSCRIBING):
            if not service.mic_enabled:
                self._set_footer_status(
                    "Enable the microphone toggle first", _STATUS_ERROR
                )
                return
            if getattr(self, "_asr_starting", False):
                return
            self._asr_starting = True
            self._set_footer_status("Starting recording…", _STATUS_NEUTRAL)

            def _start_worker():
                try:
                    service.start_recording()
                except Exception:
                    pass
                finally:
                    self._asr_starting = False

            threading.Thread(
                target=_start_worker, daemon=True, name="asr-rec-start"
            ).start()


    # APPLIES PROGRAMMATIC/EXTERNAL TEXT CHANGES AND UPDATES WORD WRAPPING.
    def on_asr_input_changed(self, sender=None, app_data=None):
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


    # CLEARS ALL TEXT FROM THE LEFT TRANSCRIPT BOX AND RESTORES PLACEHOLDER.
    def on_asr_clear_clicked(self, sender=None, app_data=None):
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


    # TRUE WHEN A LANGUAGE CHANGE MAY BE APPLIED.
    # Language selection only affects the NEXT recording: while a
    # recording/transcription session is active the live session keeps its
    # start-time language, so clicks are ignored rather than misleadingly
    # updating the UI. (Done here instead of enabled=False because DearPyGui
    # renders disabled buttons with dark fallback colors — "black shadows".)
    def _language_change_allowed(self) -> bool:
        service = getattr(self, "_asr_service", None)
        if service is None:
            return True
        return service.state not in (
            RecordingState.RECORDING,
            RecordingState.TRANSCRIBING,
        )


    # THE LEFT LANGUAGE BUTTON: RE-AFFIRMS IT AS THE ACTIVE LANGUAGE.
    def on_asr_lang_source_clicked(self, *args):
        if not self._language_change_allowed():
            return
        self._set_active_language(self._lang_source)


    # THE RIGHT LANGUAGE BUTTON: PROMOTES IT TO THE ACTIVE LANGUAGE.
    def on_asr_lang_target_clicked(self, *args):
        if not self._language_change_allowed():
            return
        self._swap_languages()


    # THE SWAP BUTTON: EXCHANGES SOURCE AND TARGET LANGUAGES.
    def on_asr_lang_swap_clicked(self, *args):
        if not self._language_change_allowed():
            return
        self._swap_languages()


    # EXCHANGES SOURCE AND TARGET LANGUAGES.
    def _swap_languages(self):
        self._lang_source, self._lang_target = self._lang_target, self._lang_source
        self._set_active_language(self._lang_source)


    # SETS THE ACTIVE LANGUAGE AND UPDATES THE UI.
    def _set_active_language(self, code: str):
        code = get_language(code).code
        self._lang_source = code
        if self._lang_target == code:
            self._lang_target = SPANISH.code if code == ENGLISH.code else ENGLISH.code
        self._asr_service.set_language(code)
        self._asr_last_error_text = ""
        self._render_language_buttons()
        self._set_footer_status(f"Whisper: {language_name(code)}", _STATUS_NEUTRAL)


    # DRAINS SERVICE EVENTS & EDITOR INTERACTIONS ONCE PER RENDER FRAME.
    def _asr_poll(self):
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
                if self._switch_on:
                    self._set_footer_status(
                        "Microphone on — click the mic icon to record", _STATUS_NEUTRAL
                    )

        self._poll_editor_mouse()
        self._drain_editor_input_queue()
        self._advance_stream_reveal()
        self._sync_stream_backlog_footer()
        self._sync_transport_badges()
        if getattr(self, "_pending_scroll_to_caret", False):
            self._pending_scroll_to_caret = False
            self._ensure_caret_visible()
        self._render_editor_caret_and_selection()


    # SHOWS AN HONEST BACKLOG READOUT WHILE THE STREAM QUEUE BUILDS UP.
    # While recording, a slow backend leaves chunks waiting for a worker;
    # the footer then reports how many are queued and the estimated catch-up
    # time, instead of silently showing stale transcript text as if live.
    # Only engages at depth >= 2 so normal healthy streaming keeps its
    # existing footer messages.
    def _sync_stream_backlog_footer(self):
        service = getattr(self, "_asr_service", None)
        if service is None:
            return
        if service.state != RecordingState.RECORDING:
            self._last_queue_depth = 0
            return
        try:
            depth = int(getattr(service, "stream_queue_depth", 0) or 0)
        except (TypeError, ValueError):
            depth = 0
        previous = getattr(self, "_last_queue_depth", 0)
        self._last_queue_depth = depth
        if depth < 2 or depth == previous:
            return
        workers = max(
            1, int(getattr(getattr(service, "config", None), "stream_http_max_workers", 4))
        )
        try:
            per_request = float(getattr(service, "stream_avg_request_s", 0.0) or 0.0)
        except (TypeError, ValueError):
            per_request = 0.0
        if per_request > 0:
            eta_s = depth * per_request / workers
            self._set_footer_status(
                f"Recording… {depth} chunks in queue (~{eta_s:.0f}s to catch up)",
                _STATUS_RECORDING,
            )
        else:
            self._set_footer_status(
                f"Recording… {depth} chunks in queue",
                _STATUS_RECORDING,
            )


    # UPDATES THE TITLE-BAR BADGES (ASR + WS) FROM THE ACTIVE TRANSPORT.
    # ASR dot: blue = standby (or HTTP fallback waiting for WS), green =
    # live on WS. WS dot: green = link up, red = down. DearPyGui is only
    # touched when the state signature actually changes. A one-shot footer
    # notice announces transport transitions while recording.
    def _sync_transport_badges(self):
        # No DearPyGui context (unit tests, pre-render): never touch DPG.
        if not getattr(self, "_dpg_context_ready", False):
            return
        service = getattr(self, "_asr_service", None)
        if service is None:
            return
        if not dpg.does_item_exist("asr_ready_pill_dot"):
            return
        try:
            status = service.transport_status
        except Exception:
            status = {"mode": "none", "ws_healthy": False}
        mode = status.get("mode", "none")
        ws_healthy = bool(status.get("ws_healthy", False))
        recording = service.state == RecordingState.RECORDING
        sig = (recording, mode, ws_healthy)
        if sig == getattr(self, "_last_badge_sig", None):
            return
        self._last_badge_sig = sig

        ws_dot = _WS_DOT_OK if ws_healthy else _WS_DOT_DOWN
        if dpg.does_item_exist("asr_ws_pill_dot"):
            dpg.configure_item("asr_ws_pill_dot", fill=ws_dot, color=ws_dot)

        if recording and mode == "ws":
            asr_color, asr_text = _ASR_DOT_LIVE, "ASR Live"
        elif recording and mode == "http":
            asr_color, asr_text = _ASR_DOT_STANDBY, "ASR HTTP"
        else:
            asr_color, asr_text = _ASR_DOT_STANDBY, "ASR Ready"
        dpg.configure_item("asr_ready_pill_dot", fill=asr_color, color=asr_color)
        if dpg.does_item_exist("asr_ready_text"):
            dpg.configure_item("asr_ready_text", label=asr_text)

        prev_mode = getattr(self, "_last_transport_mode", None)
        self._last_transport_mode = mode
        if prev_mode is not None and prev_mode != mode and recording:
            if mode == "http":
                self._set_footer_status(
                    "WS connection lost — streaming via HTTP backup",
                    _STATUS_TRANSCRIBING,
                )
            elif prev_mode == "http" and mode == "ws":
                self._set_footer_status(
                    "WS recovered — live streaming restored",
                    _STATUS_READY,
                )


    # HANDLES A STATE CHANGE EVENT FROM THE SERVICE.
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


    # HANDLES A FINAL TRANSCRIPT EVENT FROM THE SERVICE.
    def _on_transcript_event(self, result):
        _asr_log(f"transcript event received ({result.elapsed_ms} ms, lang={result.language})")
        text = (result.text or "").strip()
        if not text:
            return

        max_chars = self._asr_service.config.max_transcript_chars
        current = (self._transcript_raw_text or "").strip()
        combined = f"{current} {text}" if current else text
        combined = combined[-max_chars:]

        self._set_transcript_raw(combined, caret_raw=len(combined), scroll_to_caret=True)
        self._render_latency(result.elapsed_ms)
        self._last_transcript_elapsed_ms = result.elapsed_ms
        if self._asr_service.state == RecordingState.RECORDING:
            self._set_footer_status(
                f"Recording… transcript ready • {result.elapsed_ms} ms",
                _STATUS_RECORDING,
            )
        else:
            self._set_footer_status(f"Transcript ready • {result.elapsed_ms} ms", _STATUS_READY)


    # APPENDS ONE LIVE STREAMING UTTERANCE TO THE TRANSCRIPT AS IT ARRIVES.
    def _on_stream_transcript(self, text):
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


    # APPLIES THE INITIAL CONTROLLER STATE TO THE FRESHLY BUILT UI.
    def _asr_sync_initial_ui(self):
        self._render_switch()
        self._render_mic_state()
        self._render_language_buttons()
        self._render_counter(0)


    # RELEASES CAPTURE RESOURCES WHEN THE WINDOW CLOSES.
    def _asr_shutdown(self):
        service = getattr(self, "_asr_service", None)
        if service is not None:
            try:
                service.shutdown()
            except Exception:
                pass