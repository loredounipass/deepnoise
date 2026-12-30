"""
AI ASR transport layer.

Moves bytes between the application and the remote Whisper ASR webservice.
Deliberately free of recording, state-machine and UI concerns: the
:class:`WhisperAsrClient` only speaks the service wire protocol and maps
low-level failures onto domain errors.
"""

from .errors import (
    ConnectionFailure,
    HttpStatusFailure,
    MalformedResponse,
    TimeoutFailure,
    TransportError,
)
from .http_client import HttpClient
from .whisper_client import WhisperAsrClient

__all__ = [
    "ConnectionFailure",
    "HttpStatusFailure",
    "MalformedResponse",
    "TimeoutFailure",
    "TransportError",
    "HttpClient",
    "WhisperAsrClient",
]