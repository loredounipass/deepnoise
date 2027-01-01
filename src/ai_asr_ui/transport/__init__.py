"""
AI ASR transport layer.

Moves bytes between the application and the remote Whisper ASR webservice.
Deliberately free of recording, state-machine and UI concerns: the
:class:`WhisperAsrClient` only speaks the service wire protocol and maps
low-level failures onto domain errors.
"""

from .adaptive import BackoffPolicy, LatencyTracker
from .errors import (
    ConnectionFailure,
    HttpStatusFailure,
    MalformedResponse,
    TimeoutFailure,
    TransportError,
)
from .http_client import HttpClient
from .http_stream import HttpChunkStreamClient
from .whisper_client import WhisperAsrClient
from .ws_stream import AsrStreamClient, StreamConnectionError

__all__ = [
    "BackoffPolicy",
    "LatencyTracker",
    "ConnectionFailure",
    "HttpStatusFailure",
    "MalformedResponse",
    "TimeoutFailure",
    "TransportError",
    "HttpClient",
    "HttpChunkStreamClient",
    "WhisperAsrClient",
    "AsrStreamClient",
    "StreamConnectionError",
]