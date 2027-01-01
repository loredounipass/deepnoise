"""Recording-control methods of the transcription service.

Mixin for :class:`TranscriptionService`: language / mic-enable intent,
start/stop recording, the max-duration timer and streaming-vs-batch
transport selection. Shared state lives on the composed class.
"""

import threading
import time
from typing import Optional

from ...domain.languages import get_language
from ...domain.models import RecordingState
from ...transport.http_stream import HttpChunkStreamClient
from ...transport.ws_stream import StreamConnectionError
from ..audio_capture import CaptureError
from ..audio_segmenter import AudioSegmenter
from .events import EVENT_ERROR, EVENT_MIC_ENABLED
from .failover_stream import FailoverStream
from .session import _StreamSession

class _RecordingControlMixin:
    """Language / mic / start / stop methods (mixed into TranscriptionService)."""

    # SETS THE TRANSCRIPTION LANGUAGE USED FOR THE NEXT REQUEST.
    def set_language(self, code: str):
        with self._lock:
            self._language = get_language(code).code


    # ARMS/DISARMS THE MICROPHONE. DISARMING WHILE RECORDING STOPS IT.
    def set_mic_enabled(self, enabled: bool):
        enabled = bool(enabled)
        if enabled:
            try:
                self._capture.arm()
            except Exception as err:
                message = str(err) or f"Could not enable the microphone: {err}"
                with self._lock:
                    self._mic_enabled = False
                self._emit(EVENT_MIC_ENABLED, False)
                self._emit(EVENT_ERROR, message)
                return
            with self._lock:
                self._mic_enabled = True
            self._emit(EVENT_MIC_ENABLED, True)
            return

        with self._lock:
            self._mic_enabled = False
            state = self._state
        self._emit(EVENT_MIC_ENABLED, False)
        if state == RecordingState.RECORDING:
            self.stop_recording()
        self._capture.disarm()


    # FLIPS THE MICROPHONE ARMING STATE AND RETURNS THE ACTUAL NEW VALUE.
    def toggle_mic_enabled(self) -> bool:
        with self._lock:
            new_value = not self._mic_enabled
        self.set_mic_enabled(new_value)
        return self.mic_enabled


    # BEGINS CAPTURING AUDIO. ALLOWED FROM IDLE AND WHILE OLD CHUNKS DRAIN.
    def start_recording(self):
        with self._capture_gate:
            self._start_recording()


    # INTERNAL: ACTUALLY STARTS CAPTURE AFTER ACQUIRING THE CAPTURE GATE.
    def _start_recording(self):
        with self._lock:
            if self._shutting_down:
                return
            if not self._mic_enabled:
                disabled = True
                language = self._language
            elif self._active_mode is not None or self._state == RecordingState.RECORDING:
                return
            else:
                disabled = False
                self._active_mode = "starting"
                language = self._language
                self._publish_state_locked()
        if disabled:
            self._emit(
                EVENT_ERROR,
                "Microphone is disabled. Enable it with the toggle first.",
            )
            return

        try:
            armed = bool(self._capture.is_armed)
        except Exception:
            armed = False
        if not armed:
            try:
                self._capture.check_access()
            except Exception as err:
                self._restore_state_after_failure()
                self._emit(
                    EVENT_ERROR,
                    str(err) or "Could not access the microphone.",
                )
                return

        stream = self._try_open_stream(language)
        if stream is not None:
            try:
                ambient = float(getattr(self._capture, "ambient_rms", 0.0) or 0.0)
            except Exception:
                ambient = 0.0
            try:
                cap_rate = int(
                    getattr(
                        self._capture,
                        "capture_rate",
                        getattr(self._capture, "sample_rate_hz", self.config.sample_rate_hz),
                    )
                    or self.config.sample_rate_hz
                )
            except Exception:
                cap_rate = int(self.config.sample_rate_hz)
            segmenter = AudioSegmenter(
                capture_rate=cap_rate,
                target_rate=self.config.sample_rate_hz,
                chunk_interval_s=self.config.stream_chunk_interval_s,
                silence_ms=self.config.stream_silence_ms,
                min_chunk_seconds=self.config.stream_chunk_min_seconds,
                initial_noise_floor=ambient,
                on_chunk=stream.send_chunk,
            )
            session = _StreamSession(stream, segmenter, language)
            try:
                self._capture.start_streaming(segmenter)
            except Exception as err:
                try:
                    stream.close()
                except Exception:
                    pass
                self._restore_state_after_failure()
                self._emit(
                    EVENT_ERROR,
                    str(err) or "Could not start streaming capture.",
                )
                return
            with self._lock:
                self._active_mode = "stream"
                self._active_session = session
                self._sessions.add(session)
                self._stream = stream
                self._segmenter = segmenter
                self._stream_language = language
                self._stream_stop_event = session.stop_event
                self._publish_state_locked()
            thread = threading.Thread(
                target=self._stream_session,
                args=(stream, session.stop_event, session),
                name="asr-stream-session",
                daemon=True,
            )
            session.thread = thread
            try:
                thread.start()
            except Exception as err:
                try:
                    self._capture.stop_streaming()
                except Exception:
                    pass
                try:
                    stream.close()
                except Exception:
                    pass
                with self._lock:
                    self._sessions.discard(session)
                    if self._active_session is session:
                        self._active_session = None
                        self._active_mode = None
                    if self._stream is stream:
                        self._stream = None
                        self._stream_stop_event = None
                    if self._segmenter is segmenter:
                        self._segmenter = None
                    self._publish_state_locked()
                self._emit(
                    EVENT_ERROR,
                    f"Could not start the streaming listener: {err}",
                )
                return
            capture_desc = ""
            try:
                describe = getattr(self._capture, "describe", None)
                if callable(describe):
                    capture_desc = describe()
            except Exception:
                capture_desc = ""
            self._log(
                f"streaming started: lang={language} capture={capture_desc} "
                f"rate={self._capture.capture_rate} "
                f"heartbeat={self.config.stream_chunk_interval_s}s "
                f"silence={self.config.stream_silence_ms}ms "
                f"min_chunk={self.config.stream_chunk_min_seconds}s"
            )
        else:
            try:
                self._capture.start()
            except Exception as err:
                self._restore_state_after_failure()
                self._emit(
                    EVENT_ERROR,
                    str(err) or "Could not start audio capture.",
                )
                return
            with self._lock:
                self._active_mode = "batch"
                self._publish_state_locked()

        self._arm_max_timer()


    # RESTORES STATE TO IDLE AFTER A FAILED START ATTEMPT.
    def _restore_state_after_failure(self):
        with self._lock:
            self._active_mode = None
            self._active_session = None
            self._publish_state_locked()


    # ARMS THE MAX-DURATION TIMER THAT AUTO-STOPS RECORDING.
    def _arm_max_timer(self):
        with self._lock:
            if self._max_timer is not None:
                self._max_timer.cancel()
                self._max_timer = None
            timer = threading.Timer(
                self.config.max_recording_seconds, self._on_max_duration
            )
            timer.daemon = True
            self._max_timer = timer
            timer.start()


    # ATTEMPTS TO OPEN A STREAMING SESSION; RETURNS NONE WHEN UNAVAILABLE.
    def _try_open_stream(self, language: str) -> Optional[object]:
        if not self.config.stream_enabled:
            return None
        transport = (
            getattr(self.config, "stream_transport", "http") or "http"
        ).strip().lower()
        if transport == "http":
            stream = HttpChunkStreamClient(
                config=self.config, asr_client=self._client
            )
            try:
                stream.connect(language)
                return stream
            except Exception as err:
                try:
                    stream.close()
                except Exception:
                    pass
                self._emit(
                    EVENT_ERROR,
                    f"Live streaming unavailable ({err}); recording in batch mode.",
                )
                return None
        # "ws" (and any unknown value): WebSocket primary with automatic
        # HTTP failover + recovery. The service health memory skips the WS
        # attempt while the backend recently proved WS-unreachable, so a
        # dead backend does not cost a 10 s connect timeout every recording.
        stream = FailoverStream(
            config=self.config,
            asr_client=self._client,
            ws_suppressed=time.monotonic() < getattr(self, "_ws_down_until", 0.0),
            on_ws_down=self._note_ws_down,
            on_ws_up=self._note_ws_up,
        )
        try:
            stream.connect(language)
            return stream
        except StreamConnectionError as err:
            self._emit(
                EVENT_ERROR,
                f"Live streaming unavailable ({err}); recording in batch mode.",
            )
            return None
        except Exception as err:
            try:
                stream.close()
            except Exception:
                pass
            self._emit(
                EVENT_ERROR,
                f"Live streaming unavailable ({err}); recording in batch mode.",
            )
            return None

    # RECORDS A WEBSOCKET FAILURE SO THE NEXT RECORDING SKIPS THE WS ATTEMPT.
    def _note_ws_down(self, retry_after_s: float) -> None:
        self._ws_down_until = time.monotonic() + max(0.0, float(retry_after_s))

    # CLEARS THE WEBSOCKET FAILURE MEMORY WHEN THE LINK RECOVERS.
    def _note_ws_up(self) -> None:
        self._ws_down_until = 0.0


    # STOPS RECORDING WHEN THE MAX-DURATION TIMER FIRES.
    def _on_max_duration(self):
        if self.state == RecordingState.RECORDING:
            self.stop_recording()


    # STOPS CAPTURE; STREAMING CHUNKS FINISH IN THE BACKGROUND.
    def stop_recording(self):
        with self._capture_gate:
            self._stop_recording()


    # INTERNAL: ACTUALLY STOPS CAPTURE AFTER ACQUIRING THE CAPTURE GATE.
    def _stop_recording(self):
        with self._lock:
            if (
                self._state != RecordingState.RECORDING
                or self._active_mode is None
                or self._active_mode == "starting"
            ):
                return
            mode = self._active_mode
            session = self._active_session
            language = self._language
            self._active_mode = None
            self._active_session = None
            if mode == "batch":
                self._pending_batches += 1
            self._publish_state_locked()
            timer = self._max_timer
            self._max_timer = None

        if timer is not None:
            timer.cancel()

        if mode == "stream" and session is not None:
            session.stop_requested_at = time.monotonic()
            try:
                self._capture.stop_streaming()
            except CaptureError as err:
                self._log(f"stop_streaming failed: {err}")
            except Exception as err:
                self._log(f"stop_streaming failed: {err}")
            try:
                session.stream.request_stop()
            except Exception as err:
                self._log(f"request_stop failed: {err}")
            return

        try:
            chunk = self._capture.stop()
        except Exception as err:
            with self._lock:
                self._pending_batches = max(0, self._pending_batches - 1)
                self._publish_state_locked()
            self._emit(
                EVENT_ERROR,
                str(err) or "Could not stop audio capture.",
            )
            return
        threading.Thread(
            target=self._transcribe_batch_worker,
            args=(chunk, language),
            name="asr-batch-worker",
            daemon=True,
        ).start()