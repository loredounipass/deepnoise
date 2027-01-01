"""Transcription orchestration service (the logic layer).

Coordinates microphone capture, language selection and the Whisper transport
client behind an explicit state machine. Results and state changes are emitted
onto a thread-safe event queue that the UI layer drains on its render thread.

Composes the recording-control, batch and streaming mixins; owns the shared
state (``__init__``), the read-only properties and the event/state plumbing.
"""

import queue
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Set

from ...config import AsrServiceConfig, DEFAULT_ASR_CONFIG
from ...domain.languages import get_language
from ...domain.models import RecordingState, TranscriptResult
from ...transport.adaptive import BackoffPolicy
from ...transport.whisper_client import WhisperAsrClient
from ..audio_capture import MicrophoneCapture
from ..audio_segmenter import AudioSegmenter
from ..system_audio import MixedAudioCapture
from .events import EVENT_STATE, Event
from .session import _StreamSession
from .service_batch import _BatchTranscriptionMixin
from .service_recording import _RecordingControlMixin
from .service_stream import _StreamSessionMixin

class TranscriptionService(
    _RecordingControlMixin,
    _BatchTranscriptionMixin,
    _StreamSessionMixin,
):
    """State machine orchestrating capture -> transport -> transcript events."""

    # INITIALIZE THE SERVICE WITH CLIENT, CONFIG, EVENT CALLBACK AND LOGGER.
    def __init__(
        self,
        asr_client: Optional[WhisperAsrClient] = None,
        config: Optional[AsrServiceConfig] = None,
        on_event: Optional[Callable[[str, object], None]] = None,
        log_fn: Optional[Callable[[str], None]] = None,
    ):
        self.config = config or DEFAULT_ASR_CONFIG
        self._log_fn = log_fn

        def _log(message: str):
            if self._log_fn is not None:
                try:
                    self._log_fn(message)
                except Exception:
                    pass

        self._log = _log
        self._client = asr_client or WhisperAsrClient(config=self.config)
        self._batch_backoff = BackoffPolicy(
            base_s=float(getattr(self.config, "retry_base_delay_s", 1.0)),
            cap_s=float(getattr(self.config, "retry_max_delay_s", 15.0)),
            max_amplification=float(
                getattr(self.config, "retry_max_amplification", 4.0)
            ),
        )
        if getattr(self.config, "capture_system_audio", False):
            self._capture = MixedAudioCapture(
                sample_rate_hz=self.config.sample_rate_hz,
                channels=self.config.channels,
                max_seconds=self.config.max_recording_seconds,
                capture_system=True,
                echo_suppression=bool(
                    getattr(self.config, "echo_suppression", True)
                ),
            )
            self._log("capture: microphone + system audio (loopback) mixed")
        else:
            self._capture = MicrophoneCapture(
                sample_rate_hz=self.config.sample_rate_hz,
                channels=self.config.channels,
                max_seconds=self.config.max_recording_seconds,
            )
            self._log("capture: microphone only")

        self._lock = threading.RLock()
        self._capture_gate = threading.RLock()
        self._state = RecordingState.IDLE
        self._mic_enabled = True
        self._language = get_language("").code

        self._events: "queue.Queue[Event]" = queue.Queue()
        self._on_event = on_event
        self._max_timer: Optional[threading.Timer] = None
        self._transcript_history: List[TranscriptResult] = []

        self._active_mode: Optional[str] = None
        self._active_session: Optional[_StreamSession] = None
        self._sessions: Set[_StreamSession] = set()
        self._pending_batches = 0

        self._stream = None
        self._stream_stop_event: Optional[threading.Event] = None
        self._segmenter: Optional[AudioSegmenter] = None
        self._stream_language: str = self._language
        self._shutting_down = False
        # Monotonic deadline; while now < this, new recordings skip the
        # WebSocket attempt (it proved unreachable recently) and start on the
        # HTTP backup instead. Reset as soon as the WS link recovers.
        self._ws_down_until = 0.0


    # RETURNS THE CURRENT RECORDING STATE.
    @property
    def state(self) -> RecordingState:
        with self._lock:
            return self._state


    # RETURNS TRUE WHEN THE MICROPHONE IS ENABLED.
    @property
    def mic_enabled(self) -> bool:
        with self._lock:
            return self._mic_enabled


    # RETURNS THE NUMBER OF LIVE-STREAM CHUNKS ACCEPTED BUT NOT YET RELEASED
    # (0 when not streaming). Lets the UI show an honest backlog readout.
    @property
    def stream_queue_depth(self) -> int:
        with self._lock:
            stream = self._stream
        depth = getattr(stream, "queued_chunks", None)
        try:
            return int(depth) if depth is not None else 0
        except (TypeError, ValueError):
            return 0


    # RETURNS THE EWMA ROUND-TRIP LATENCY OF STREAM REQUESTS IN SECONDS
    # (0 when unknown). Used with the queue depth to estimate catch-up time.
    @property
    def stream_avg_request_s(self) -> float:
        with self._lock:
            stream = self._stream
        latency = getattr(stream, "avg_request_latency_s", None)
        try:
            return float(latency) if latency is not None else 0.0
        except (TypeError, ValueError):
            return 0.0


    # RETURNS THE ACTIVE STREAM TRANSPORT STATUS FOR THE UI BADGES:
    # {"mode": "ws"|"http"|"none", "ws_healthy": bool}. Plain (non-failover)
    # transports report their own mode; with no active stream the status is
    # idle, and ws_healthy mirrors the WS health memory (green unless the
    # backend recently proved WS-unreachable).
    @property
    def transport_status(self) -> Dict[str, Any]:
        with self._lock:
            stream = self._stream
        getter = getattr(stream, "transport_status", None)
        if callable(getter):
            try:
                status = getter()
                if isinstance(status, dict):
                    return status
            except Exception:
                pass
        ws_ok = time.monotonic() >= getattr(self, "_ws_down_until", 0.0)
        return {"mode": "none", "ws_healthy": ws_ok}


    # RETURNS THE ACTIVE TRANSCRIPTION LANGUAGE CODE.
    @property
    def active_language(self) -> str:
        with self._lock:
            return self._language


    # RETURNS A COPY OF THE TRANSCRIPT RESULT HISTORY.
    @property
    def history(self) -> List[TranscriptResult]:
        with self._lock:
            return list(self._transcript_history)


    # RETURNS THE NUMBER OF STREAMING SESSIONS STILL DRAINING / ACTIVE.
    @property
    def pending_sessions(self) -> int:
        with self._lock:
            return len(self._sessions) + self._pending_batches


    # DERIVES THE RECORDING STATE FROM ACTIVE MODES AND SESSIONS.
    def _derive_state_locked(self) -> RecordingState:
        if self._active_mode is not None:
            return RecordingState.RECORDING
        if self._sessions or self._pending_batches > 0:
            return RecordingState.TRANSCRIBING
        return RecordingState.IDLE


    # UPDATES AND EMITS THE STATE ATOMICALLY UNDER THE LOCK.
    def _publish_state_locked(self) -> RecordingState:
        new_state = self._derive_state_locked()
        if new_state != self._state:
            self._state = new_state
            if not self._shutting_down:
                self._emit(EVENT_STATE, new_state)
        return self._state


    # RETURNS TRUE WHEN THE SERVICE IS SHUTTING DOWN.
    def _is_shutting_down(self) -> bool:
        with self._lock:
            return self._shutting_down


    # RESETS THE STATE TO IDLE AND EMITS THE TRANSITION.
    def _reset_to_idle(self):
        with self._lock:
            self._state = RecordingState.IDLE
            if not self._shutting_down:
                self._emit(EVENT_STATE, RecordingState.IDLE)


    # RELEASES CAPTURE + STREAMING RESOURCES. SAFE TO CALL MULTIPLE TIMES.
    def shutdown(self):
        with self._capture_gate:
            with self._lock:
                self._shutting_down = True
                if self._max_timer is not None:
                    self._max_timer.cancel()
                    self._max_timer = None
                sessions = list(self._sessions)
                stream = self._stream
                self._active_session = None
                self._active_mode = None
                self._state = RecordingState.IDLE
            for session in sessions:
                try:
                    session.stop_event.set()
                except Exception:
                    pass
                try:
                    session.stream.close()
                except Exception:
                    pass
            if stream is not None and not any(s.stream is stream for s in sessions):
                try:
                    stream.close()
                except Exception:
                    pass
            try:
                self._capture.cancel()
            except Exception:
                pass


    # PUTS AN EVENT ON THE QUEUE AND NOTIFIES THE OPTIONAL CALLBACK.
    def _emit(self, kind: str, payload: object):
        self._events.put((kind, payload))
        if self._on_event is not None:
            try:
                self._on_event(kind, payload)
            except Exception:
                pass


    # POPS UP TO LIMIT PENDING EVENTS (FOR UI-THREAD POLLING).
    def drain_events(self, limit: int = 32) -> List[Event]:
        drained: List[Event] = []
        for _ in range(limit):
            try:
                drained.append(self._events.get_nowait())
            except queue.Empty:
                break
        return drained