"""Transcription service package (split from the former transcription_service module).

Re-exports the same public API the single-module version exposed, so every
existing ``from ...transcription_service import ...`` keeps working unchanged.

* :mod:`events` - event-kind constants, ``Event`` and ``StreamTranscriptText``.
* :mod:`session` - the per-session ``_StreamSession`` state container.
* :mod:`service` - the ``TranscriptionService`` state machine.
"""

from .events import (
    EVENT_ERROR,
    EVENT_MIC_ENABLED,
    EVENT_STATE,
    EVENT_STREAM_TRANSCRIPT,
    EVENT_TRANSCRIPT,
    Event,
    StreamTranscriptText,
)
from .service import TranscriptionService

__all__ = [
    "EVENT_ERROR",
    "EVENT_MIC_ENABLED",
    "EVENT_STATE",
    "EVENT_STREAM_TRANSCRIPT",
    "EVENT_TRANSCRIPT",
    "Event",
    "StreamTranscriptText",
    "TranscriptionService",
]
