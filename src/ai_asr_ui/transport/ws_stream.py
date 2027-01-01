"""
WebSocket streaming transport client for the Whisper ASR ``/stream`` endpoint.

Speaks the streaming wire protocol documented for the backend:

* the client connects to ``wss://host/stream?language=<code>``;
* every binary message is one independently-transcribed PCM chunk
  (int16 / mono / 16 kHz) - the backend does NOT window or merge messages;
* when capture ends the client sends ``{"type": "stop"}``;
* the backend replies with one ``{"type": "transcript", ...}`` event per chunk,
  then a final ``{"type": "done", "segments": N}``.

Design notes (scale & robustness):

* The send queue is unbounded so a slow backend never drops spoken audio.
  (HTTP is the default transport for CPU backends; WebSocket remains useful
  for faster GPU backends.)
* Dedicated sender / receiver threads keep ``send`` and ``recv`` off the UI and
  capture threads; the UI drains parsed events non-blockingly via
  :meth:`AsrStreamClient.poll_events`.
* Stop is queued behind pending chunks so message ordering is preserved.
* A per-connection generation token isolates old sender/receiver threads when
  a client is closed or reconnected, so stale threads can never mutate the
  state of a newer connection.
* **Reconnect with resume**: if the link drops mid-stream, the sender thread
  re-establishes the WebSocket with adaptive backoff (a shared
  :class:`BackoffPolicy`) and keeps the SAME send queue, so queued chunks are
  delivered on the new connection. Guarantee: audio successfully sent on a
  previous connection is never re-sent (no duplication); a chunk whose send
  FAILED is retried on the new connection - if the server had actually
  received it before the socket broke, the backend may transcribe that single
  chunk twice (at-most-once per successful send, at-least-once overall).
  After ``{"type": "stop"}`` was delivered successfully, a dropped connection
  is final (the session winds down as ``"disconnected"``) - a new connection
  could not deliver the pending ``done`` anyway.

Uses the synchronous ``websocket-client`` library, which fits the app's existing
thread-per-session model without an asyncio rewrite.
"""


import queue
import threading
from typing import Any, Dict, List, Optional

import websocket  # websocket-client

from ..config import AsrServiceConfig, DEFAULT_ASR_CONFIG
from .adaptive import BackoffPolicy
from .errors import TransportError
from .ws_transport import _STOP, _StreamTransportMixin


class StreamConnectionError(TransportError):
    """Could not establish or keep the streaming WebSocket connection."""


class AsrStreamClient(_StreamTransportMixin):
    """Client for the ASR WebSocket streaming protocol (one transcript per chunk)."""

    def __init__(self, config: Optional[AsrServiceConfig] = None):
        self.config = config or DEFAULT_ASR_CONFIG
        self._ws: Optional[websocket.WebSocket] = None
        # Unbounded so a slow backend never drops spoken audio.
        self._send_queue: "queue.Queue[Any]" = queue.Queue()
        self._events: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._sender: Optional[threading.Thread] = None
        self._receiver: Optional[threading.Thread] = None
        self._running = False
        self._stop_requested = False
        self._done_seen = threading.Event()
        self._lock = threading.RLock()
        self._generation = 0
        # Set by the receiver when the link drops mid-stream; the sender owns
        # the reconnect and clears it once a new socket is installed.
        self._link_lost = threading.Event()
        # True once {"type": "stop"} was delivered successfully: a drop after
        # that point is final (a reconnect could not recover the pending done).
        self._stop_sent = False
        # Stream URL of the current session (reconnects re-use it).
        self._url: Optional[str] = None
        # Adaptive backoff for reconnect attempts (shared with the retry
        # policy: exponential + jitter + overload amplification).
        self._reconnect_policy = BackoffPolicy(
            base_s=float(getattr(self.config, "retry_base_delay_s", 1.0)),
            cap_s=float(getattr(self.config, "retry_max_delay_s", 15.0)),
            max_amplification=float(
                getattr(self.config, "retry_max_amplification", 4.0)
            ),
        )
        # Diagnostics (surfaced to logs / metrics).
        self.dropped_chunks = 0
        self.segments_received = 0
        self.reconnects = 0
        # Set only when the backend sends a real {"type":"done"}; a dropped
        # connection also releases waiters (via _done_seen) but leaves this False,
        # so callers can tell a clean finish from a transport failure.
        self.clean_finish = False
        self.last_error_code: Optional[str] = None
        self.last_error_message: Optional[str] = None

    # -- lifecycle ----------------------------------------------------------

    def connect(self, language: str) -> None:
        """Opens the stream WebSocket. Raises :class:`StreamConnectionError` on failure."""
        # Stop any previous connection on this client before creating a new one.
        self.close()
        url = f"{self.config.ws_url}?language={language}"
        try:
            ws = websocket.create_connection(
                url,
                timeout=self.config.stream_connect_timeout_s,
                suppress_origin=True,
            )
        except Exception as err:  # pragma: no cover - network dependent
            raise StreamConnectionError(
                f"Could not connect to the ASR stream: {err}"
            ) from err

        try:
            # Short socket timeout lets the receiver observe close promptly.
            ws.settimeout(0.5)
        except Exception:
            pass
        with self._lock:
            self._generation += 1
            generation = self._generation
            send_queue: "queue.Queue[Any]" = queue.Queue()
            self._send_queue = send_queue
            self._events = queue.Queue()
            self._ws = ws
            self._url = url
            self._running = True
            self._stop_requested = False
            self._done_seen.clear()
            self._link_lost.clear()
            self._stop_sent = False
            self._reconnect_policy.reset()
            self.clean_finish = False
            self.last_error_code = None
            self.last_error_message = None
            self.segments_received = 0
            self.dropped_chunks = 0
            self.reconnects = 0
            self._sender = threading.Thread(
                target=self._sender_loop,
                args=(generation, ws, send_queue),
                name="asr-ws-sender",
                daemon=True,
            )
            self._receiver = threading.Thread(
                target=self._receiver_loop,
                args=(generation, ws),
                name="asr-ws-receiver",
                daemon=True,
            )
            self._sender.start()
            self._receiver.start()

    @property
    def is_connected(self) -> bool:
        with self._lock:
            return bool(self._running and self._ws is not None and self._ws.connected)

    @property
    def finished(self) -> bool:
        """True once the receiver thread has finished (clean ``done`` OR the
        connection ended). More reliable than :attr:`is_connected` for detecting
        a peer-initiated close, which ``ws.connected`` may not reflect at once."""
        return self._done_seen.is_set()

    @property
    def queued_chunks(self) -> int:
        """Number of audio chunks waiting in the send queue."""
        with self._lock:
            q = self._send_queue
        return q.qsize()

    # -- data plane ---------------------------------------------------------

    def send_chunk(self, pcm_bytes: bytes) -> bool:
        """Queues one PCM chunk for sending without dropping audio."""
        if not pcm_bytes:
            return False
        with self._lock:
            if not self._running or self._stop_requested:
                return False
            q = self._send_queue
        q.put_nowait(bytes(pcm_bytes))
        return True

    def request_stop(self) -> None:
        """Signals end-of-capture. The sender flushes pending chunks, then sends stop."""
        with self._lock:
            if self._stop_requested or not self._running:
                return
            self._stop_requested = True
            q = self._send_queue
        q.put_nowait(_STOP)

    def wait_for_done(self, timeout: Optional[float] = None) -> bool:
        """Blocks until the backend sends ``done`` (or the connection winds down).

        Returns ``True`` as soon as the receiver finishes (clean ``done`` OR a
        dropped connection). Use :meth:`finish_status` to tell the two apart.
        """
        wait = (
            float(getattr(self.config, "stream_finalize_timeout_s", 900.0))
            if timeout is None
            else timeout
        )
        return self._done_seen.wait(wait)

    def finish_status(self) -> str:
        """``"done"`` on a clean finish, ``"error"``/``"disconnected"`` otherwise."""
        with self._lock:
            clean = self.clean_finish
            err_code = self.last_error_code
        if clean:
            return "done"
        if err_code:
            return "error"
        return "disconnected"

    def poll_events(self, limit: int = 32) -> List[Dict[str, Any]]:
        """Non-blocking drain of parsed server events (for the render/UI thread)."""
        events: List[Dict[str, Any]] = []
        with self._lock:
            q = self._events
        for _ in range(limit):
            try:
                events.append(q.get_nowait())
            except queue.Empty:
                break
        return events

    def close(self) -> None:
        """Hard-closes the connection and joins worker threads. Safe to call twice."""
        with self._lock:
            self._generation += 1
            self._running = False
            self._stop_requested = True
            ws, self._ws = self._ws, None
            sender, self._sender = self._sender, None
            receiver, self._receiver = self._receiver, None
            # New queue: any old sender holding the previous one cannot feed
            # into a later reconnected session.
            self._send_queue = queue.Queue()
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        for thread in (sender, receiver):
            if (
                thread is not None
                and thread.is_alive()
                and thread is not threading.current_thread()
            ):
                thread.join(timeout=2.0)
        self._done_seen.set()
