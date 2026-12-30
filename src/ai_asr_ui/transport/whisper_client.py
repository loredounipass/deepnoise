"""
Whisper ASR transport client.

Knows the Whisper webservice wire protocol (the ``/asr`` endpoint, its query
parameters, the multipart ``audio_file`` field and the plain-text response)
and maps transport failures onto domain errors. Contains no recording, state
machine or UI logic, which keeps it reusable and easy to test.
"""

import time
from typing import Optional
from urllib.parse import urljoin

from ..config import AsrServiceConfig, DEFAULT_ASR_CONFIG
from ..domain.languages import get_language
from ..domain.models import (
    AsrError,
    AsrRejectedError,
    AsrUnavailableError,
    EmptyTranscriptError,
    TranscriptResult,
)
from .errors import HttpStatusFailure, TransportError
from .http_client import HttpClient


class WhisperAsrClient:
    """Transport client for the Whisper ASR webservice ``/asr`` endpoint."""

    def __init__(
        self,
        http: Optional[HttpClient] = None,
        config: Optional[AsrServiceConfig] = None,
    ):
        self.config = config or DEFAULT_ASR_CONFIG
        self._http = http or HttpClient(timeout_s=self.config.request_timeout_s)

    @property
    def asr_url(self) -> str:
        """Absolute URL of the ``/asr`` transcription endpoint."""
        base = self.config.base_url.rstrip("/") + "/"
        return urljoin(base, self.config.asr_path.lstrip("/"))

    def transcribe(
        self,
        audio_bytes: bytes,
        language: str,
        audio_seconds: float = 0.0,
        filename: str = "recording.wav",
    ) -> TranscriptResult:
        """Uploads ``audio_bytes`` and returns the transcript.

        Raises domain errors (:class:`AsrUnavailableError`,
        :class:`AsrRejectedError`, :class:`EmptyTranscriptError`) on failure.
        """
        if not audio_bytes:
            raise EmptyTranscriptError("No audio was provided for transcription.")

        lang = get_language(language)
        query = {
            "task": self.config.task,  # always "transcribe"; never "translate"
            "output": self.config.output_format,
            "language": lang.code,
            "encode": "true" if self.config.encode else "false",
        }
        if self.config.vad_filter:
            query["vad_filter"] = "true"
        if self.config.word_timestamps:
            query["word_timestamps"] = "true"

        started = time.monotonic()
        try:
            _status, _headers, body = self._http.post_multipart(
                self.asr_url,
                query=query,
                file_field="audio_file",
                filename=filename,
                file_bytes=audio_bytes,
                file_content_type="audio/wav",
            )
        except HttpStatusFailure as err:
            raise self._classify_http_error(err) from err
        except TransportError as err:
            raise AsrUnavailableError(str(err)) from err

        elapsed_ms = int((time.monotonic() - started) * 1000)
        text = body.decode("utf-8", "replace").strip()
        if not text:
            raise EmptyTranscriptError("Whisper did not detect speech in this recording.")

        return TranscriptResult(
            text=text,
            language=lang.code,
            elapsed_ms=elapsed_ms,
            audio_seconds=audio_seconds,
        )

    def _classify_http_error(self, err: HttpStatusFailure) -> AsrError:
        """Maps an HTTP status failure onto a meaningful domain error."""
        code = err.status_code
        detail = (err.body or "").strip()
        if code >= 500:
            message = f"The Whisper service reported an internal error (HTTP {code})."
            if detail:
                message = f"{message} {detail}"
            return AsrUnavailableError(message)
        message = f"The Whisper service rejected the audio (HTTP {code})."
        if detail:
            message = f"{message} {detail}"
        return AsrRejectedError(message, status_code=code)