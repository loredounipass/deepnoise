"""
Low-level HTTP transport client (Python standard library only).

A minimal, dependency-free HTTP/1.1 multipart/form-data client used by the AI
ASR transport layer. It is intentionally agnostic of Whisper semantics: it
only moves bytes, applies query parameters, and reports transport-level
failures using the exceptions in :mod:`.errors`.

Robustness notes
----------------
* **Adaptive timeouts**: callers may pass a per-request ``timeout_s`` that
  overrides the instance default (the ASR client uses an adaptive deadline
  derived from observed latency + audio length).
* **POST-safe redirects**: a ``30x`` redirect on an audio upload must NOT be
  followed by silently downgrading the request to GET (urllib's default for
  301/302/303), which would drop the multipart body and transcribe nothing.
  The redirect handler here preserves the method and body (307/308 semantics)
  for every redirect code, with a hop limit to avoid loops.
* **Bounded body read**: the response body is read incrementally against a
  wall-clock deadline so a server that accepts the connection but dribbles
  bytes cannot hold a request open indefinitely.
* **Keep-alive pooling**: urllib opens (and closes) a connection per request.
  The ASR workload is many small uploads to ONE origin, often from several
  workers, so the repeated TCP+TLS handshake dominates. A tiny per-origin pool
  of idle :mod:`http.client` connections reuses the socket across requests
  (POST-preserving redirects included); any pooled failure that is safe to
  retry (connection could not be established, or a stale pooled socket died
  before any response) falls back to the urllib path exactly once, preserving
  every timeout / redirect / bounded-read semantic above. Definitive outcomes
  (an HTTP status, a response timeout) are NEVER retried on the fallback path,
  so a slow backend is not charged twice.
"""


import http.client
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Dict, List, Mapping, Optional, Tuple

from .errors import (
    ConnectionFailure,
    HttpStatusFailure,
    TimeoutFailure,
)
from .http_multipart import (
    _MAX_REDIRECTS,
    _PostPreservingRedirectHandler,
    _RetryViaFreshConnection,
    _encode_multipart,
)
from .http_pool import _HttpPoolMixin


# Chunk size for the bounded incremental body read.
_READ_CHUNK = 65_536


class HttpClient(_HttpPoolMixin):
    """A tiny synchronous HTTP client specialized for ASR audio uploads."""

    def __init__(self, timeout_s: float = 120.0, verify_tls: bool = True):
        self.timeout_s = float(timeout_s)
        if verify_tls:
            self._opener = urllib.request.build_opener(_PostPreservingRedirectHandler())
        else:
            context = ssl._create_unverified_context()
            self._opener = urllib.request.build_opener(
                urllib.request.HTTPSHandler(context=context),
                _PostPreservingRedirectHandler(),
            )
        # Keep-alive pool: idle http.client connections per origin. Each popped
        # connection belongs to exactly one in-flight request until released,
        # so pooled sockets are never shared concurrently across threads.
        self._pool_lock = threading.Lock()
        self._pool: Dict[Tuple[str, str, int], List[http.client.HTTPConnection]] = {}
        # Set by close(): connections released afterwards are closed at once
        # instead of re-entering a pool nobody will drain again.
        self._pool_closed = False
        self._ssl_context = (
            ssl.create_default_context()
            if verify_tls
            else ssl._create_unverified_context()
        )

    def _build_url(self, url: str, query: Optional[Mapping[str, str]]) -> str:
        if not query:
            return url
        encoded = urllib.parse.urlencode({k: v for k, v in query.items() if v is not None})
        if not encoded:
            return url
        separator = "&" if urllib.parse.urlsplit(url).query else "?"
        return f"{url}{separator}{encoded}"

    def _resolve_timeout(self, timeout_s: Optional[float]) -> float:
        if timeout_s is None:
            return self.timeout_s
        return max(0.1, float(timeout_s))

    def _read_body_bounded(self, response, timeout: float) -> bytes:
        """Reads the response body against a wall-clock deadline.

        The per-socket timeout already bounds a single stalled read; this adds a
        total budget so a server that dribbles many small chunks cannot hold the
        request open past the deadline.
        """
        deadline = time.monotonic() + timeout
        parts = []
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutFailure(
                    f"The ASR service did not finish responding within {timeout:.0f}s."
                )
            chunk = response.read(_READ_CHUNK)
            if not chunk:
                break
            parts.append(chunk)
            if len(chunk) < _READ_CHUNK:
                break
        return b"".join(parts)

    def _pooled_request(
        self,
        method: str,
        url: str,
        body: Optional[bytes],
        headers: Mapping[str, str],
        timeout: float,
    ) -> Tuple[int, Mapping[str, str], bytes]:
        """Executes one request over a pooled keep-alive connection.

        Follows redirects with POST-preserving semantics (307/308 for every
        code, hop-capped) and a bounded body read, matching the urllib path.
        Raises :class:`_RetryViaFreshConnection` only for failures that happen
        BEFORE any response and are safe to retry on a fresh connection;
        definitive outcomes (HTTP status, response timeout) are raised directly
        so a slow backend is never charged twice.
        """
        current_url = url
        hops = 0
        while True:
            parts = urllib.parse.urlsplit(current_url)
            scheme = (parts.scheme or "http").lower()
            host = parts.hostname
            if not host:
                raise _RetryViaFreshConnection("no host in URL")
            try:
                port = parts.port or (443 if scheme == "https" else 80)
            except ValueError as err:
                raise _RetryViaFreshConnection(str(err)) from err
            target = urllib.parse.urlunsplit(
                ("", "", parts.path or "/", parts.query, "")
            )
            key = (scheme, host, port)
            conn = self._pool_acquire(key, scheme, host, port, timeout)
            try:
                conn.request(method, target, body=body, headers=dict(headers))
            except TimeoutError as err:
                # The request itself timed out: the server may hold it.
                # Never retry on a second connection (would double the stall).
                self._close_conn(conn)
                raise TimeoutFailure(
                    f"The ASR service did not respond within {timeout:.0f}s."
                ) from err
            except (OSError, http.client.HTTPException) as err:
                # Connect/send failed (DNS, refused, stale pooled socket):
                # no response was produced, so one fresh-connection retry
                # is safe.
                self._close_conn(conn)
                raise _RetryViaFreshConnection(str(err)) from err
            try:
                response = conn.getresponse()
            except TimeoutError as err:
                # Request fully sent, server still thinking: definitive.
                self._close_conn(conn)
                raise TimeoutFailure(
                    f"The ASR service did not respond within {timeout:.0f}s."
                ) from err
            except (OSError, http.client.HTTPException) as err:
                # A stale pooled socket died before any response (the server
                # closed an idle connection): retry once on a fresh one.
                self._close_conn(conn)
                raise _RetryViaFreshConnection(str(err)) from err

            status = int(response.status)
            if 300 <= status < 400:
                location = response.headers.get("location")
                if location is not None:
                    if hops >= _MAX_REDIRECTS:
                        # Fail exactly like the urllib redirect handler does;
                        # the connection is not worth pooling at this point.
                        self._close_conn(conn)
                        raise ConnectionFailure(
                            f"Too many redirects ({_MAX_REDIRECTS}) contacting "
                            "the ASR service."
                        )
                    try:
                        # Drain the redirect body so the connection stays reusable.
                        self._read_body_bounded(response, timeout)
                    except TimeoutFailure:
                        self._close_conn(conn)
                        raise
                    if not location:
                        self._pool_release(key, conn, response)
                        raise HttpStatusFailure(
                            f"ASR service returned HTTP {status}", status, ""
                        )
                    # Hand the connection back: a reusable one is popped again
                    # for the next hop (same origin), a dead one is closed and
                    # replaced. Never drop it on the floor (socket leak).
                    self._pool_release(key, conn, response)
                    # Re-issue the SAME method and body for every redirect code
                    # (POST-safe, 307/308 semantics; hop-capped above).
                    current_url = urllib.parse.urljoin(current_url, location)
                    hops += 1
                    continue
                # 3xx WITHOUT a Location header: fall through to the final
                # response handling below (body is read before any pooling).

            try:
                body_bytes = self._read_body_bounded(response, timeout)
            except BaseException:
                # A stalled/dribbling response poisons the socket: never
                # pool it, and never retry (the server may hold the request).
                self._close_conn(conn)
                raise
            if not 200 <= status < 300:
                # The response was fully read: the connection itself may
                # still be reusable, so pool it before raising the status.
                self._pool_release(key, conn, response)
                raise HttpStatusFailure(
                    f"ASR service returned HTTP {status}",
                    status,
                    body_bytes.decode("utf-8", "replace"),
                )
            self._pool_release(key, conn, response)
            return status, dict(response.headers), body_bytes

    def post_multipart(
        self,
        url: str,
        query: Optional[Mapping[str, str]] = None,
        fields: Optional[Mapping[str, str]] = None,
        file_field: str = "audio_file",
        filename: str = "audio.wav",
        file_bytes: bytes = b"",
        file_content_type: str = "audio/wav",
        timeout_s: Optional[float] = None,
    ) -> Tuple[int, Mapping[str, str], bytes]:
        """POSTs a multipart body and returns ``(status, headers, body)``.

        ``timeout_s`` overrides the instance timeout for this request (used for
        adaptive per-request deadlines). Raises :class:`.errors.HttpStatusFailure`
        for non-2xx responses and :class:`.errors.ConnectionFailure` /
        :class:`.errors.TimeoutFailure` for connectivity problems.
        """
        timeout = self._resolve_timeout(timeout_s)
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
        request.timeout = timeout
        try:
            # Prefer the pooled keep-alive path (one TCP+TLS handshake per
            # origin instead of per request). Falls back to the urllib path
            # exactly once when the failure is safe to retry on a fresh
            # connection; definitive outcomes never reach the fallback.
            return self._pooled_request("POST", request_url, body, headers, timeout)
        except _RetryViaFreshConnection:
            pass
        try:
            with self._opener.open(request, timeout=timeout) as response:
                response_body = self._read_body_bounded(response, timeout)
                return response.status, dict(response.headers), response_body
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
                    f"The ASR service did not respond within {timeout:.0f}s."
                ) from err
            raise ConnectionFailure(f"Could not reach the ASR service: {reason}") from err
        except TimeoutError as err:
            raise TimeoutFailure(
                f"The ASR service did not respond within {timeout:.0f}s."
            ) from err
        except OSError as err:
            raise ConnectionFailure(f"Network error contacting the ASR service: {err}") from err

    def get(
        self,
        url: str,
        query: Optional[Mapping[str, str]] = None,
        timeout_s: Optional[float] = None,
    ) -> Tuple[int, bytes]:
        """Performs a simple GET (used for lightweight health probes)."""
        timeout = self._resolve_timeout(timeout_s)
        request_url = self._build_url(url, query)
        request = urllib.request.Request(
            request_url,
            headers={"User-Agent": "DeepNoise-ASR/1.0", "Accept": "*/*"},
            method="GET",
        )
        request.timeout = timeout
        try:
            # Pooled keep-alive path first (same safe-fallback rules as POST).
            status, _headers, body = self._pooled_request(
                "GET",
                request_url,
                None,
                {"User-Agent": "DeepNoise-ASR/1.0", "Accept": "*/*"},
                timeout,
            )
            return status, body
        except _RetryViaFreshConnection:
            pass
        try:
            with self._opener.open(request, timeout=timeout) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as err:
            raise HttpStatusFailure(f"ASR service returned HTTP {err.code}", err.code) from err
        except urllib.error.URLError as err:
            reason = getattr(err, "reason", err)
            if isinstance(reason, (TimeoutError,)) or "timed out" in str(reason).lower():
                raise TimeoutFailure(
                    f"The ASR service did not respond within {timeout:.0f}s."
                ) from err
            raise ConnectionFailure(f"Could not reach the ASR service: {err.reason}") from err
        except TimeoutError as err:
            raise TimeoutFailure(
                f"The ASR service did not respond within {timeout:.0f}s."
            ) from err
        except OSError as err:
            raise ConnectionFailure(f"Network error contacting the ASR service: {err}") from err
