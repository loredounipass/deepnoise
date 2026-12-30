"""
Low-level HTTP transport client (Python standard library only).

A minimal, dependency-free HTTP/1.1 multipart/form-data client used by the AI
ASR transport layer. It is intentionally agnostic of Whisper semantics: it
only moves bytes, applies query parameters, and reports transport-level
failures using the exceptions in :mod:`.errors`.
"""

import ssl
import urllib.error
import urllib.parse
import urllib.request
import uuid
from typing import Mapping, Optional, Tuple

from .errors import (
    ConnectionFailure,
    HttpStatusFailure,
    TimeoutFailure,
)


def _encode_multipart(
    fields: Mapping[str, str],
    file_field: str,
    filename: str,
    file_bytes: bytes,
    file_content_type: str,
) -> Tuple[bytes, str]:
    """Encodes a ``multipart/form-data`` body with a single binary file field.

    Returns the encoded body and the generated boundary string.
    """
    boundary = f"----DeepNoiseASR{uuid.uuid4().hex}"
    crlf = b"\r\n"
    boundary_bytes = boundary.encode("ascii")
    parts = []

    # Plain text fields (none required by /asr, but kept for generality).
    for key, value in fields.items():
        parts.append(b"--" + boundary_bytes)
        parts.append(f'Content-Disposition: form-data; name="{key}"'.encode("utf-8"))
        parts.append(b"Content-Type: text/plain; charset=utf-8")
        parts.append(b"")
        parts.append(str(value).encode("utf-8"))

    # Binary audio file field.
    parts.append(b"--" + boundary_bytes)
    parts.append(
        f'Content-Disposition: form-data; name="{file_field}"; filename="{filename}"'.encode("utf-8")
    )
    parts.append(f"Content-Type: {file_content_type}".encode("utf-8"))
    parts.append(b"")
    parts.append(file_bytes)

    parts.append(b"--" + boundary_bytes + b"--")
    parts.append(b"")
    return crlf.join(parts), boundary


class HttpClient:
    """A tiny synchronous HTTP client specialized for ASR audio uploads."""

    def __init__(self, timeout_s: float = 120.0, verify_tls: bool = True):
        self.timeout_s = float(timeout_s)
        if verify_tls:
            self._opener = urllib.request.build_opener()
        else:
            context = ssl._create_unverified_context()
            self._opener = urllib.request.build_opener(
                urllib.request.HTTPSHandler(context=context)
            )

    def _build_url(self, url: str, query: Optional[Mapping[str, str]]) -> str:
        if not query:
            return url
        encoded = urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
        if not encoded:
            return url
        separator = "&" if urllib.parse.urlsplit(url).query else "?"
        return f"{url}{separator}{encoded}"

    def post_multipart(
        self,
        url: str,
        query: Optional[Mapping[str, str]] = None,
        fields: Optional[Mapping[str, str]] = None,
        file_field: str = "audio_file",
        filename: str = "audio.wav",
        file_bytes: bytes = b"",
        file_content_type: str = "audio/wav",
    ) -> Tuple[int, Mapping[str, str], bytes]:
        """POSTs a multipart body and returns ``(status, headers, body)``.

        Raises :class:`.errors.HttpStatusFailure` for non-2xx responses and
        :class:`.errors.ConnectionFailure` / :class:`.errors.TimeoutFailure`
        for connectivity problems.
        """
        request_url = self._build_url(url, query)
        body, boundary = _encode_multipart(
            fields or {}, file_field, filename, file_bytes, file_content_type
        )
        headers = {
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "text/plain, application/json;q=0.9, */*;q=0.8",
            "User-Agent": "DeepNoise-ASR/1.0",
            "Content-Length": str(len(body)),
        }

        request = urllib.request.Request(request_url, data=body, headers=headers, method="POST")
        try:
            with self._opener.open(request, timeout=self.timeout_s) as response:
                return response.status, dict(response.headers), response.read()
        except urllib.error.HTTPError as err:
            err_body = ""
            try:
                err_body = err.read().decode("utf-8", "replace")
            except Exception:
                pass
            raise HttpStatusFailure(
                f"ASR service returned HTTP {err.code}", err.code, err_body
            ) from err
        except urllib.error.URLError as err:
            reason = getattr(err, "reason", err)
            if isinstance(reason, (TimeoutError,)) or "timed out" in str(reason).lower():
                raise TimeoutFailure(
                    f"The ASR service did not respond within {self.timeout_s:.0f}s."
                ) from err
            raise ConnectionFailure(f"Could not reach the ASR service: {reason}") from err
        except TimeoutError as err:
            raise TimeoutFailure(
                f"The ASR service did not respond within {self.timeout_s:.0f}s."
            ) from err
        except OSError as err:
            raise ConnectionFailure(f"Network error contacting the ASR service: {err}") from err

    def get(self, url: str, query: Optional[Mapping[str, str]] = None) -> Tuple[int, bytes]:
        """Performs a simple GET (used for lightweight health probes)."""
        request_url = self._build_url(url, query)
        request = urllib.request.Request(
            request_url,
            headers={"User-Agent": "DeepNoise-ASR/1.0", "Accept": "*/*"},
            method="GET",
        )
        try:
            with self._opener.open(request, timeout=self.timeout_s) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as err:
            raise HttpStatusFailure(f"ASR service returned HTTP {err.code}", err.code) from err
        except urllib.error.URLError as err:
            raise ConnectionFailure(f"Could not reach the ASR service: {err.reason}") from err
        except OSError as err:
            raise ConnectionFailure(f"Network error contacting the ASR service: {err}") from err