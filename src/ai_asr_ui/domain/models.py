"""
AI ASR domain models and error hierarchy.

Pure dataclasses and exceptions shared by the transport and service layers.
Nothing here performs I/O or depends on a UI framework, which keeps the
business rules unit-testable in isolation.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Optional


class RecordingState(Enum):
    """States of the microphone capture / transcription state machine."""

    IDLE = "idle"
    RECORDING = "recording"
    TRANSCRIBING = "transcribing"


class AsrError(Exception):
    """Base class for every AI ASR domain error."""


class AsrUnavailableError(AsrError):
    """The Whisper service could not be reached or failed internally (5xx)."""


class AsrRejectedError(AsrError):
    """The Whisper service rejected the request (typically a 4xx response)."""

    # INITIALIZE THE ERROR WITH AN OPTIONAL HTTP STATUS CODE.
    def __init__(self, message: str, status_code: Optional[int] = None):
        super().__init__(message)
        self.status_code = status_code


class EmptyTranscriptError(AsrError):
    """Whisper processed the audio but detected no speech."""


@dataclass(frozen=True)
class RecordingChunk:
    """Raw captured audio (WAV-encoded PCM) awaiting transcription."""

    data: bytes
    sample_rate_hz: int
    duration_seconds: float

    # RETURNS TRUE WHEN THE CHUNK HAS NO AUDIO DATA.
    @property
    def is_empty(self) -> bool:
        return not self.data


@dataclass(frozen=True)
class TranscriptResult:
    """A successful transcription outcome."""

    text: str
    language: str
    elapsed_ms: int
    audio_seconds: float