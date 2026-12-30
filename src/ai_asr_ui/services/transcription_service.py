"""
Transcription orchestration service (the logic layer).

Coordinates microphone capture, language selection and the Whisper transport
client behind an explicit state machine. Results and state changes are emitted
onto a thread-safe event queue that the UI layer drains on its render thread.

This module intentionally contains no DearPyGui imports, so the whole business
flow (capture -> upload -> transcript) is unit-testable in isolation.
"""

import queue
import threading
from typing import Callable, List, Optional, Tuple

from ..config import AsrServiceConfig, DEFAULT_ASR_CONFIG
from ..domain.languages import get_language
from ..domain.models import (
    AsrError,
    EmptyTranscriptError,
    RecordingState,
    TranscriptResult,
)
from ..transport.whisper_client import WhisperAsrClient
from .audio_capture import CaptureError, MicrophoneCapture

# Event kinds emitted onto the queue (payload type in comments).
EVENT_STATE = "state"              # payload: RecordingState
EVENT_TRANSCRIPT = "transcript"    # payload: TranscriptResult
EVENT_ERROR = "error"              # payload: str (user-facing message)
EVENT_MIC_ENABLED = "mic_enabled"  # payload: bool

Event = Tuple[str, object]


class TranscriptionService:
    """State machine orchestrating capture -> transport -> transcript events."""

    def __init__(
        self,
        asr_client: Optional[WhisperAsrClient] = None,
        config: Optional[AsrServiceConfig] = None,
        on_event: Optional[Callable[[str, object], None]] = None,
    ):
        self.config = config or DEFAULT_ASR_CONFIG
        self._client = asr_client or WhisperAsrClient(config=self.config)
        self._capture = MicrophoneCapture(
            sample_rate_hz=self.config.sample_rate_hz,
            channels=self.config.channels,
            max_seconds=self.config.max_recording_seconds,
        )

        self._lock = threading.RLock()
        self._state = RecordingState.IDLE
        self._mic_enabled = True  # the toggle starts armed (enabled)
        self._language = get_language("").code

        self._events: "queue.Queue[Event]" = queue.Queue()
        self._on_event = on_event
        self._max_timer: Optional[threading.Timer] = None
        self._transcript_history: List[TranscriptResult] = []

    # --- read-only state ---------------------------------------------------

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

    # --- intent (called from the UI thread) --------------------------------

    def set_language(self, code: str):
        """Sets the transcription language used for the next request."""
        with self._lock:
            self._language = get_language(code).code

    def set_mic_enabled(self, enabled: bool):
        """Arms/disarms the microphone. Disarming while recording stops it."""
        with self._lock:
            self._mic_enabled = bool(enabled)
            mic_enabled = self._mic_enabled
            state = self._state
        self._emit(EVENT_MIC_ENABLED, mic_enabled)
        if not mic_enabled and state == RecordingState.RECORDING:
            self.stop_recording()

    def toggle_mic_enabled(self) -> bool:
        """Flips the microphone arming state and returns the new value."""
        with self._lock:
            new_value = not self._mic_enabled
        self.set_mic_enabled(new_value)
        return new_value

    def start_recording(self):
        """Begins capturing audio. No-op unless the mic is enabled and idle."""
        with self._lock:
            if not self._mic_enabled:
                self._emit(
                    EVENT_ERROR,
                    "Microphone is disabled. Enable it with the toggle first.",
                )
                return
            if self._state != RecordingState.IDLE:
                return
            self._state = RecordingState.RECORDING

        self._emit(EVENT_STATE, RecordingState.RECORDING)
        try:
            self._capture.start()
        except CaptureError as err:
            with self._lock:
                self._state = RecordingState.IDLE
            self._emit(EVENT_ERROR, str(err))
            return

        # Enforce the hard duration cap from a background timer.
        self._max_timer = threading.Timer(
            self.config.max_recording_seconds, self._on_max_duration
        )
        self._max_timer.daemon = True
        self._max_timer.start()

    def _on_max_duration(self):
        if self.state == RecordingState.RECORDING:
            self.stop_recording()

    def stop_recording(self):
        """Stops capture and starts transcription in a background thread."""
        with self._lock:
            if self._state != RecordingState.RECORDING:
                return
            self._state = RecordingState.TRANSCRIBING
            language = self._language

        if self._max_timer is not None:
            self._max_timer.cancel()
            self._max_timer = None

        self._emit(EVENT_STATE, RecordingState.TRANSCRIBING)
        threading.Thread(
            target=self._finalize_and_transcribe, args=(language,), daemon=True
        ).start()

    def _finalize_and_transcribe(self, language: str):
        """Worker: finalizes capture, uploads audio, emits the result."""
        try:
            chunk = self._capture.stop()
        except CaptureError as err:
            self._reset_to_idle()
            self._emit(EVENT_ERROR, str(err))
            return

        if chunk.is_empty:
            self._reset_to_idle()
            self._emit(EVENT_ERROR, "No audio was captured. Try recording again.")
            return

        try:
            result = self._client.transcribe(
                audio_bytes=chunk.data,
                language=language,
                audio_seconds=chunk.duration_seconds,
            )
        except EmptyTranscriptError:
            self._reset_to_idle()
            self._emit(EVENT_ERROR, "Whisper did not detect speech in this recording.")
            return
        except AsrError as err:
            self._reset_to_idle()
            self._emit(EVENT_ERROR, str(err))
            return
        except Exception as err:  # defensive: never crash the worker silently
            self._reset_to_idle()
            self._emit(EVENT_ERROR, f"Unexpected error during transcription: {err}")
            return

        with self._lock:
            self._transcript_history.append(result)
        self._reset_to_idle()
        self._emit(EVENT_TRANSCRIPT, result)

    def _reset_to_idle(self):
        with self._lock:
            self._state = RecordingState.IDLE
        self._emit(EVENT_STATE, RecordingState.IDLE)

    def shutdown(self):
        """Releases capture resources. Safe to call multiple times."""
        with self._lock:
            if self._max_timer is not None:
                self._max_timer.cancel()
                self._max_timer = None
        self._capture.cancel()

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