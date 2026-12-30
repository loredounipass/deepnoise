"""
AI ASR domain layer.

Pure business objects shared across the transport and service layers:
language registry, data models, state machine states and the error
hierarchy. Contains no I/O and no UI dependencies.
"""

from .languages import (
    ENGLISH,
    SPANISH,
    SUPPORTED_LANGUAGES,
    Language,
    get_language,
    language_name,
    swap_pair,
)
from .models import (
    AsrError,
    AsrRejectedError,
    AsrUnavailableError,
    EmptyTranscriptError,
    RecordingChunk,
    RecordingState,
    TranscriptResult,
)

__all__ = [
    "ENGLISH",
    "SPANISH",
    "SUPPORTED_LANGUAGES",
    "Language",
    "get_language",
    "language_name",
    "swap_pair",
    "AsrError",
    "AsrRejectedError",
    "AsrUnavailableError",
    "EmptyTranscriptError",
    "RecordingChunk",
    "RecordingState",
    "TranscriptResult",
]