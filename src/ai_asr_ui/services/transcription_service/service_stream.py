"""Live-streaming session methods of the transcription service.

Mixin for :class:`TranscriptionService`: draining backend stream events,
the per-session pump thread, timeout handling and session finalization.
"""

import threading
import time
from typing import Optional

from ...domain.models import RecordingState, TranscriptResult
from ...textutils.transcript_quality import sanitize_transcript_text
from .events import (
    EVENT_ERROR,
    EVENT_STATE,
    EVENT_STREAM_TRANSCRIPT,
    StreamTranscriptText,
)
from .session import _StreamSession

class _StreamSessionMixin:
    """Streaming-session methods (mixed into TranscriptionService)."""

    # TRANSLATES ONE BACKEND STREAM EVENT INTO A SERVICE EVENT.
    def _handle_stream_event(self, event: dict, session: Optional[_StreamSession] = None):
        with self._lock:
            if self._shutting_down:
                return
            etype = event.get("type")
            if etype == "transcript":
                raw_text = (event.get("text") or "").strip()
                if session is not None:
                    text = session.sanitizer.clean(raw_text)
                else:
                    text = sanitize_transcript_text(raw_text)
                if text:
                    result = TranscriptResult(
                        text=text,
                        language=str(
                            event.get("language")
                            or (
                                session.language
                                if session is not None
                                else self._stream_language
                            )
                        ),
                        elapsed_ms=int(event.get("elapsed_ms") or 0),
                        audio_seconds=float(event.get("audio_seconds") or 0.0),
                    )
                    self._append_history_locked(result)
                    self._emit(
                        EVENT_STREAM_TRANSCRIPT,
                        StreamTranscriptText(
                            text,
                            elapsed_ms=result.elapsed_ms,
                            language=result.language,
                            audio_seconds=result.audio_seconds,
                        ),
                    )
            elif etype == "error":
                if session is not None:
                    session.error_notified = True
                message = event.get("message") or "Transcription error"
                code = event.get("code")
                self._emit(
                    EVENT_ERROR, f"{message} ({code})" if code else message
                )


    # DRAINS ALL CURRENTLY QUEUED STREAM EVENTS (BOUNDED PER LOOP).
    def _drain_stream_events(self, stream, session: Optional[_StreamSession]) -> None:
        for _ in range(64):
            events = stream.poll_events(limit=256)
            if not events:
                break
            for event in events:
                self._handle_stream_event(event, session)


    # APPLIES THE STREAM CLIENT'S BACKEND-SPEED CHUNK-INTERVAL SUGGESTION.
    # A fast backend (GPU, low RTF) shortens chunks for more responsive
    # transcripts; a struggling backend (RTF > 1) lengthens them so fewer
    # requests pile up. The segmenter reads chunk_interval_s per block, so
    # the change takes effect on the next heartbeat without a reset.
    def _apply_stream_interval_suggestion(self, stream, seg) -> None:
        if seg is None:
            return
        suggest = getattr(stream, "suggested_chunk_interval_s", None)
        if suggest is None:
            return
        try:
            current = float(getattr(seg, "chunk_interval_s", 0.0))
            target = float(suggest)
        except (TypeError, ValueError):
            return
        if target > 0.0 and abs(current - target) >= 0.5:
            seg.chunk_interval_s = target
            self._log(
                f"adaptive chunk interval: {current:.1f}s -> {target:.1f}s "
                f"(backend RTF {getattr(stream, 'backend_rtf_s', 0.0):.2f})"
            )


    # RETURNS TRUE WHEN A STOPPED SESSION HAS EXCEEDED ITS FINALIZE TIMEOUT.
    def _session_timed_out(self, stream, session: _StreamSession) -> bool:
        if session.stop_requested_at is None:
            return False
        if not getattr(stream, "stop_requested", True):
            return False
        timeout = float(self.config.stream_finalize_timeout_s)
        return (time.monotonic() - session.stop_requested_at) >= timeout


    # PUMPS STREAM EVENTS INTO SERVICE EVENTS, THEN FINALIZES THE SESSION.
    def _stream_session(self, stream, stop_event: threading.Event, session=None):
        seg = session.segmenter if session is not None else self._segmenter
        last_diag = time.monotonic()
        try:
            while not stop_event.is_set():
                self._drain_stream_events(stream, session)
                if stream.finished:
                    break
                if session is not None and self._session_timed_out(stream, session):
                    self._log(
                        f"stream session timed out after stop "
                        f"(status={stream.finish_status()})"
                    )
                    break
                now = time.monotonic()
                if now - last_diag >= 2.0:
                    last_diag = now
                    try:
                        self._apply_stream_interval_suggestion(stream, seg)
                    except Exception:
                        pass
                    blocks = getattr(seg, "blocks_fed", -1) if seg is not None else -1
                    peak = getattr(seg, "peak_rms", 0.0) if seg is not None else 0.0
                    emitted = getattr(seg, "chunks_emitted", -1) if seg is not None else -1
                    discarded = getattr(seg, "chunks_discarded", -1) if seg is not None else -1
                    self._log(
                        f"stream diag: connected={stream.is_connected} blocks={blocks} "
                        f"peak_rms={peak:.4f} emitted={emitted} discarded={discarded} "
                        f"segments={stream.segments_received} dropped={stream.dropped_chunks} "
                        f"queued={stream.queued_chunks}"
                    )
                time.sleep(0.05)

            if session is None and stop_event.is_set() and not stream.finished:
                deadline = time.monotonic() + float(
                    self.config.stream_finalize_timeout_s
                )
                while not stream.finished:
                    self._drain_stream_events(stream, session)
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    stream.wait_for_done(timeout=min(0.05, remaining))
                self._drain_stream_events(stream, session)
            else:
                self._drain_stream_events(stream, session)
        except Exception as exc:
            self._log(f"stream session error: {exc}")
        finally:
            if session is None:
                self._finish_legacy_stream_session(stream)
            else:
                self._complete_stream_session(session, stream)


    # COMPLETES A STREAM SESSION: LOGS, FLUSHES CAPTURE, EMITS FINAL EVENTS.
    def _complete_stream_session(self, session: _StreamSession, stream) -> None:
        status = stream.finish_status()
        segments_got = stream.segments_received
        err_msg = stream.last_error_message
        seg = session.segmenter
        self._log(
            f"stream session end: status={status} "
            f"emitted={getattr(seg, 'chunks_emitted', -1)} "
            f"discarded={getattr(seg, 'chunks_discarded', -1)} "
            f"segments={segments_got} dropped={stream.dropped_chunks}"
        )
        with self._capture_gate:
            with self._lock:
                was_active = self._active_session is session
                timer = None
                if was_active:
                    self._active_session = None
                    self._active_mode = None
                    timer = self._max_timer
                    self._max_timer = None
                    self._publish_state_locked()
            if timer is not None:
                timer.cancel()
            if was_active:
                try:
                    if self._capture.is_streaming:
                        self._capture.stop_streaming()
                except Exception as err:
                    self._log(f"capture stop after stream end failed: {err}")
        try:
            self._drain_stream_events(stream, session)
        except Exception:
            pass
        try:
            stream.close()
        except Exception:
            pass
        with self._lock:
            self._sessions.discard(session)
            if self._stream is stream:
                self._stream = None
                self._stream_stop_event = None
            if self._segmenter is seg:
                self._segmenter = None
            self._publish_state_locked()
            if self._shutting_down:
                return
            if status != "done":
                if not session.error_notified:
                    self._emit(
                        EVENT_ERROR,
                        err_msg
                        or "Connection timed out or disconnected before transcription finished.",
                    )
            elif segments_got == 0 and self._state == RecordingState.IDLE:
                self._emit(
                    EVENT_ERROR,
                    "Whisper did not detect speech in this recording.",
                )


    # FINALIZES A STREAM PASSED DIRECTLY TO _STREAM_SESSION (TEST PATH).
    def _finish_legacy_stream_session(self, stream) -> None:
        seg = self._segmenter
        emitted_total = getattr(seg, "chunks_emitted", -1) if seg is not None else -1
        discarded_total = getattr(seg, "chunks_discarded", -1) if seg is not None else -1
        self._log(
            f"stream session end: status={stream.finish_status()} "
            f"emitted={emitted_total} discarded={discarded_total} "
            f"segments={stream.segments_received} dropped={stream.dropped_chunks}"
        )
        self._segmenter = None
        status = stream.finish_status()
        segments_got = stream.segments_received
        err_msg = stream.last_error_message
        if status != "done":
            try:
                if self._capture.is_streaming:
                    self._capture.cancel()
            except Exception:
                pass
        try:
            self._drain_stream_events(stream, None)
        except Exception:
            pass
        try:
            stream.close()
        except Exception:
            pass
        with self._lock:
            if self._stream is stream:
                self._stream = None
            self._stream_stop_event = None
            self._state = RecordingState.IDLE
            if self._shutting_down:
                return
            self._emit(EVENT_STATE, RecordingState.IDLE)
            if status != "done":
                self._emit(
                    EVENT_ERROR,
                    err_msg
                    or "Connection timed out or disconnected before transcription finished.",
                )
            elif segments_got == 0:
                self._emit(
                    EVENT_ERROR,
                    "Whisper did not detect speech in this recording.",
                )