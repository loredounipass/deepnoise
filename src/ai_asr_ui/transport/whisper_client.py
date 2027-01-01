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
from ..textutils.transcript_quality import sanitize_transcript_text
from .adaptive import LatencyTracker
from .errors import HttpStatusFailure, TimeoutFailure, TransportError
from .http_client import HttpClient


class WhisperAsrClient:
    """Transport client for the Whisper ASR webservice ``/asr`` endpoint."""

    def __init__(
        self,
        http: Optional[HttpClient] = None,
        config: Optional[AsrServiceConfig] = None,
        latency_tracker: Optional[LatencyTracker] = None,
    ):
        self.config = config or DEFAULT_ASR_CONFIG
        self._http = http or HttpClient(timeout_s=self.config.request_timeout_s)
        # Shared, thread-safe latency memory. Streaming workers and batch
        # uploads all go through one client instance, so they learn the
        # backend's speed together and adapt their deadlines cooperatively.
        self._latency = latency_tracker or LatencyTracker(
            alpha=float(getattr(self.config, "request_latency_alpha", 0.3))
        )

    @property
    def asr_url(self) -> str:
        """Absolute URL of the ``/asr`` transcription endpoint."""
        base = self.config.base_url.rstrip("/") + "/"
        return urljoin(base, self.config.asr_path.lstrip("/"))

    @property
    def health_url(self) -> str:
        """Absolute URL of the ``/health`` endpoint."""
        base = self.config.base_url.rstrip("/") + "/"
        return urljoin(base, "health")

    @property
    def latency_tracker(self) -> LatencyTracker:
        return self._latency

    def close(self) -> None:
        """Releases pooled keep-alive connections (idempotent, never raises).

        Callers that own this client (i.e. constructed it themselves) should
        call this when done with it so idle sockets are not held until GC.
        """
        close = getattr(self._http, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass

    def adaptive_timeout_s(self, audio_seconds: float = 0.0) -> float:
        """Predicts the per-request timeout for ``audio_seconds`` of audio.

        Adapts to the backend's observed latency and the clip length, bounded by
        ``request_min_timeout_s`` .. ``request_timeout_s``.
        """
        return self._latency.predict_timeout(
            audio_seconds,
            min_s=float(getattr(self.config, "request_min_timeout_s", 45.0)),
            max_s=float(getattr(self.config, "request_timeout_s", 180.0)),
            safety=float(getattr(self.config, "request_latency_safety", 2.5)),
            per_second=float(getattr(self.config, "request_per_second_allowance", 2.0)),
            grace_s=float(getattr(self.config, "request_grace_s", 15.0)),
        )

    def health(self, timeout_s: float = 5.0) -> bool:
        """Lightweight liveness probe (``GET /health``). Returns True on 2xx.

        Never raises: any transport/HTTP failure is reported as ``False`` so it
        is safe to call from recovery / diagnostics paths.
        """
        try:
            status, _body = self._http.get(self.health_url, timeout_s=timeout_s)
            return 200 <= int(status) < 300
        except Exception:
            return False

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

        # Adaptive deadline: scales with observed backend latency and the clip
        # length instead of a single fixed timeout, so slow-but-healthy requests
        # are not aborted and stuck ones are not held forever.
        timeout_s = self.adaptive_timeout_s(audio_seconds)
        started = time.monotonic()
        try:
            _status, _headers, body = self._http.post_multipart(
                self.asr_url,
                query=query,
                file_field="audio_file",
                filename=filename,
                file_bytes=audio_bytes,
                file_content_type="audio/wav",
                timeout_s=timeout_s,
            )
        except HttpStatusFailure as err:
            raise self._classify_http_error(err) from err
        except TimeoutFailure as err:
            # Censored observation: teach the tracker the backend needed at
            # least this long, so future deadlines grow toward the ceiling.
            self._latency.record_timeout(time.monotonic() - started)
            raise AsrUnavailableError(str(err)) from err
        except TransportError as err:
            raise AsrUnavailableError(str(err)) from err

        elapsed_s = time.monotonic() - started
        elapsed_ms = int(elapsed_s * 1000)
        self._latency.observe(elapsed_s)
        text = sanitize_transcript_text(body.decode("utf-8", "replace"))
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