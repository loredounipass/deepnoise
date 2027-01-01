"""Transcription orchestration service (the logic layer).

Coordinates microphone capture, language selection and the Whisper transport
client behind an explicit state machine. Results and state changes are emitted
onto a thread-safe event queue that the UI layer drains on its render thread.

Composes the recording-control, batch and streaming mixins; owns the shared
state (``__init__``), the read-only properties and the event/state plumbing.
"""

import queue
import threading
from typing import Callable, List, Optional, Set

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
        # Adaptive backoff for the batch (non-streaming) upload path so a
        # transient backend blip does not fail an entire recording.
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
        # Serializes capture transitions (start/stop/end/fatal-shutdown) so a
        # new recording can never race an old capture being stopped/flushed
        # (for example when the max-duration timer fires on another thread).
        self._capture_gate = threading.RLock()
        self._state = RecordingState.IDLE
        self._mic_enabled = True
        self._language = get_language("").code

        self._events: "queue.Queue[Event]" = queue.Queue()
        self._on_event = on_event
        self._max_timer: Optional[threading.Timer] = None
        self._transcript_history: List[TranscriptResult] = []

        # Active capture mode ("stream"/"batch") and sessions draining in background.
        self._active_mode: Optional[str] = None
        self._active_session: Optional[_StreamSession] = None
        self._sessions: Set[_StreamSession] = set()
        self._pending_batches = 0

        # Legacy/diagnostic attributes kept for logs and test compatibility.
        self._stream = None
        self._stream_stop_event: Optional[threading.Event] = None
        self._segmenter: Optional[AudioSegmenter] = None
        self._stream_language: str = self._language
        self._shutting_down = False

    @property
    def state(self) -> RecordingState:
        with self._lock:
            return self._state

    @property
    def mic_enabled(self) -> bool:
        with self._lock:
            return self._mic_enabled

    @property
    def active_language(self) -> str:
        with self._lock:
            return self._language

    @property
    def history(self) -> List[TranscriptResult]:
        with self._lock:
            return list(self._transcript_history)

    @property
    def pending_sessions(self) -> int:
        """Number of streaming sessions still draining / active."""
        with self._lock:
            return len(self._sessions) + self._pending_batches

    def _derive_state_locked(self) -> RecordingState:
        if self._active_mode is not None:
            return RecordingState.RECORDING
        if self._sessions or self._pending_batches > 0:
            return RecordingState.TRANSCRIBING
        return RecordingState.IDLE

    def _publish_state_locked(self) -> RecordingState:
        """Updates and emits the state atomically under ``self._lock``.

        Emitting under the lock guarantees that state events are queued in the
        same order as the transitions, even when a background session finishes
        while another recording is starting or stopping.
        """
        new_state = self._derive_state_locked()
        if new_state != self._state:
            self._state = new_state
            if not self._shutting_down:
                self._emit(EVENT_STATE, new_state)
        return self._state

    def _is_shutting_down(self) -> bool:
        with self._lock:
            return self._shutting_down

    def _reset_to_idle(self):
        with self._lock:
            self._state = RecordingState.IDLE
            if not self._shutting_down:
                self._emit(EVENT_STATE, RecordingState.IDLE)

    def shutdown(self):
        """Releases capture + streaming resources. Safe to call multiple times."""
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

    # --- event plumbing ----------------------------------------------------

    def _emit(self, kind: str, payload: object):
        self._events.put((kind, payload))
        if self._on_event is not None:
            try:
                self._on_event(kind, payload)
            except Exception:
                pass

    def drain_events(self, limit: int = 32) -> List[Event]:
        """Pops up to ``limit`` pending events (for UI-thread polling)."""
        drained: List[Event] = []
        for _ in range(limit):
            try:
                drained.append(self._events.get_nowait())
            except queue.Empty:
                break
        return drained
