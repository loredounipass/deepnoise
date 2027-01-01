"""
Keep-alive connection pool for the low-level HTTP client.

Mixin for :class:`HttpClient`: a tiny per-origin pool of idle
:mod:`http.client` connections reused across requests to avoid a fresh
TCP+TLS handshake per upload.
"""


import http.client
from typing import Optional, Tuple


# Maximum idle keep-alive connections kept per origin (scheme, host, port).
_POOL_MAX_PER_ORIGIN = 4


class _HttpPoolMixin:
    """Connection-pool methods (mixed into HttpClient)."""

    # -- keep-alive pooling --------------------------------------------------

    def _make_connection(
        self, scheme: str, host: str, port: int, timeout: float
    ) -> http.client.HTTPConnection:
        if scheme == "https":
            return http.client.HTTPSConnection(
                host, port, timeout=timeout, context=self._ssl_context
            )
        return http.client.HTTPConnection(host, port, timeout=timeout)

    def _pool_acquire(
        self,
        key: Tuple[str, str, int],
        scheme: str,
        host: str,
        port: int,
        timeout: float,
    ) -> http.client.HTTPConnection:
        """Pops an idle connection for ``key`` or creates a fresh one."""
        with self._pool_lock:
            bucket = self._pool.get(key)
            conn = bucket.pop() if bucket else None
        if conn is None:
            return self._make_connection(scheme, host, port, timeout)
        # Per-request timeouts vary (adaptive deadlines): apply the new timeout
        # to the live socket and remember it in case http.client auto-reconnects.
        conn.timeout = timeout
        try:
            if conn.sock is not None:
                conn.sock.settimeout(timeout)
        except Exception:
            self._close_conn(conn)
            return self._make_connection(scheme, host, port, timeout)
        return conn

    def _pool_release(
        self,
        key: Tuple[str, str, int],
        conn: http.client.HTTPConnection,
        response: http.client.HTTPResponse,
    ) -> None:
        """Returns a fully-read response's connection to the pool, if reusable."""
        reusable = False
        try:
            reusable = conn.sock is not None and not response.will_close
        except Exception:
            reusable = False
        if not reusable:
            self._close_conn(conn)
            return
        with self._pool_lock:
            bucket = self._pool.setdefault(key, [])
            overflow = self._pool_closed or len(bucket) >= _POOL_MAX_PER_ORIGIN
            if not overflow:
                bucket.append(conn)
        if overflow:
            self._close_conn(conn)

    @staticmethod
    def _close_conn(conn: Optional[http.client.HTTPConnection]) -> None:
        if conn is None:
            return
        try:
            conn.close()
        except Exception:
            pass

    def close(self) -> None:
        """Closes all pooled keep-alive connections (safe to call twice).

        The client stays usable afterwards (fresh connections are created and
        simply not re-pooled); callers that own the client should call this
        when done so idle sockets are not held until GC.
        """
        with self._pool_lock:
            self._pool_closed = True
            buckets = list(self._pool.values())
            self._pool.clear()
        for bucket in buckets:
            for conn in bucket:
                self._close_conn(conn)
