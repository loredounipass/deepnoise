"""
Transport-layer errors.

Low-level networking failures, kept separate from the domain error hierarchy
so the whisper client can translate them into meaningful domain errors.
"""


class TransportError(Exception):
    """Base class for all transport-layer failures."""


class ConnectionFailure(TransportError):
    """Could not establish a connection to the remote host."""


class TimeoutFailure(TransportError):
    """The remote host did not respond within the allotted timeout."""


class HttpStatusFailure(TransportError):
    """The remote host returned a non-success HTTP status code."""

    # INITIALIZE THE ERROR WITH A STATUS CODE AND OPTIONAL BODY.
    def __init__(self, message: str, status_code: int, body: str = ""):
        super().__init__(message)
        self.status_code = status_code
        self.body = body


class MalformedResponse(TransportError):
    """The response could not be parsed as expected."""