"""
Multipart upload encoding, POST-safe redirect handling and the retry signal.

Support pieces for :class:`HttpClient`: the multipart/form-data encoder, the
redirect handler that never downgrades a POST upload to GET, and the internal
signal that a pooled failure is safe to retry on a fresh connection.
"""


import urllib.error
import urllib.request
import uuid
from typing import Mapping, Tuple


# Safety limit on redirect hops for a single request.
_MAX_REDIRECTS = 5


class _RetryViaFreshConnection(Exception):
    """Internal signal: the pooled path failed BEFORE any response and the
    failure is safe to retry once on a fresh (urllib) connection."""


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


class _PostPreservingRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follows redirects without downgrading a POST upload to GET.

    ``urllib``'s default handler converts 301/302/303 POSTs into GETs (dropping
    the request body). For an ASR upload that silently transcribes nothing, so
    we re-issue the SAME method and body for every redirect code (307/308
    semantics) and cap the hop count to avoid redirect loops.
    """

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        method = req.get_method()
        data = req.data

        # Count hops via an unredirected header so a looping server cannot spin
        # forever even if the scheme/host is unchanged.
        try:
            hops = int(req.get_header("X-deepnoise-redirects") or 0)
        except Exception:
            hops = 0
        if hops >= _MAX_REDIRECTS:
            raise urllib.error.URLError(
                f"Too many redirects ({_MAX_REDIRECTS}) contacting the ASR service."
            )

        if method in ("GET", "HEAD") or data is None:
            # Safe to use the default behaviour for idempotent/no-body requests.
            new_req = super().redirect_request(req, fp, code, msg, headers, newurl)
            if new_req is not None:
                new_req.add_unredirected_header(
                    "X-deepnoise-redirects", str(hops + 1)
                )
            return new_req

        # Preserve method + body. Rebuild headers without hop-by-hop fields that
        # urllib recomputes (Host, Content-Length) to avoid duplicates.
        new_headers = {}
        for key, value in req.headers.items():
            if key.lower() in ("host", "content-length"):
                continue
            new_headers[key] = value
        new_req = urllib.request.Request(
            newurl, data=data, headers=new_headers, method=method
        )
        new_req.add_unredirected_header("X-deepnoise-redirects", str(hops + 1))
        # Carry the timeout across the redirect.
        timeout = getattr(req, "timeout", None)
        if timeout is not None:
            new_req.timeout = timeout
        return new_req
