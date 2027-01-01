"""Event kinds and the streaming transcript payload type.

Shared by :mod:`session` / :mod:`service` and re-exported by the package
so existing ``from ...transcription_service import EVENT_*`` keeps working.
"""

from typing import Tuple


# Event kinds emitted onto the queue (payload type in comments).
EVENT_STATE = "state"                      # payload: RecordingState
EVENT_TRANSCRIPT = "transcript"            # payload: TranscriptResult (batch)
EVENT_STREAM_TRANSCRIPT = "stream_text"    # payload: str (one streaming utterance)
EVENT_ERROR = "error"                      # payload: str (user-facing message)
EVENT_MIC_ENABLED = "mic_enabled"          # payload: bool

Event = Tuple[str, object]


class StreamTranscriptText(str):
    """Streaming transcript text carrying its latency metadata.

    Behaves exactly like ``str`` (so existing listeners/tests can treat the
    ``EVENT_STREAM_TRANSCRIPT`` payload as plain text) while letting the UI
    show the correct latency even when several recording sessions drain
    concurrently and the shared history's last item belongs to another one.
    """

    def __new__(
        cls,
        text: str,
        elapsed_ms: int = 0,
        language: str = "",
        audio_seconds: float = 0.0,
    ):
        obj = super().__new__(cls, str(text))
        obj.elapsed_ms = int(elapsed_ms or 0)
        obj.language = str(language or "")
        obj.audio_seconds = float(audio_seconds or 0.0)
        return obj
