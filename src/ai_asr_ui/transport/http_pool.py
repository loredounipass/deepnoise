"""
Keep-alive connection pool for the low-level HTTP client.

Mixin for :class:`HttpClient`: a tiny per-origin pool of idle
:mod:`http.client` connections reused across requests to avoid a fresh
TCP+TLS handshake per upload.
"""


import http.client
from typing import Optional, Tuple


_POOL_MAX_PER_ORIGIN = 4


class _HttpPoolMixin:
    """Connection-pool methods (mixed into HttpClient)."""

    # CREATES A NEW HTTP(S) CONNECTION FOR THE GIVEN ORIGIN.
    def _make_connection(
        self, scheme: str, host: str, port: int, timeout: float
    ) -> http.client.HTTPConnection:
        if scheme == "https":
            return http.client.HTTPSConnection(
                host, port, timeout=timeout, context=self._ssl_context
            )
        return http.client.HTTPConnection(host, port, timeout=timeout)


    # POPS AN IDLE CONNECTION FOR KEY OR CREATES A FRESH ONE.
    def _pool_acquire(
        self,
        key: Tuple[str, str, int],
        scheme: str,
        host: str,
        port: int,
        timeout: float,
    ) -> http.client.HTTPConnection:
        with self._pool_lock:
            bucket = self._pool.get(key)
            conn = bucket.pop() if bucket else None
        if conn is None:
            return self._make_connection(scheme, host, port, timeout)
        conn.timeout = timeout
        try:
            if conn.sock is not None:
                conn.sock.settimeout(timeout)
        except Exception:
            self._close_conn(conn)
            return self._make_connection(scheme, host, port, timeout)
        return conn


    # RETURNS A FULLY-READ RESPONSE'S CONNECTION TO THE POOL, IF REUSABLE.
    def _pool_release(
        self,
        key: Tuple[str, str, int],
        conn: http.client.HTTPConnection,
        response: http.client.HTTPResponse,
    ) -> None:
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


    # CLOSES A SINGLE CONNECTION SAFELY.
    @staticmethod
    def _close_conn(conn: Optional[http.client.HTTPConnection]) -> None:
        if conn is None:
            return
        try:
            conn.close()
        except Exception:
            pass


    # CLOSES ALL POOLED KEEP-ALIVE CONNECTIONS (SAFE TO CALL TWICE).
    def close(self) -> None:
        with self._pool_lock:
            self._pool_closed = True
            buckets = list(self._pool.values())
            self._pool.clear()
        for bucket in buckets:
            for conn in bucket:
                self._close_conn(conn)