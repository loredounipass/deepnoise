"""Per-session state for one live streaming recording.

Bundles the stream client, segmenter, stop event, worker thread and the
cross-chunk transcript sanitizer for a single streaming session.
"""

import threading
from typing import Optional

from ...textutils.transcript_quality import StreamTranscriptSanitizer


class _StreamSession:
    """State belonging to one live streaming recording session."""

    __slots__ = (
        "stream",
        "segmenter",
        "stop_event",
        "language",
        "thread",
        "stop_requested_at",
        "error_notified",
        "sanitizer",
    )

    # INITIALIZE THE SESSION STATE WITH STREAM, SEGMENTER AND LANGUAGE.
    def __init__(self, stream, segmenter, language: str):
        self.stream = stream
        self.segmenter = segmenter
        self.stop_event = threading.Event()
        self.language = language
        self.thread: Optional[threading.Thread] = None
        self.stop_requested_at: Optional[float] = None
        self.error_notified = False
        self.sanitizer = StreamTranscriptSanitizer()