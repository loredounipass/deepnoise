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
from collections import deque
from typing import Any, Deque, Dict, List, Optional, Tuple

import websocket  # websocket-client

from ..config import AsrServiceConfig, DEFAULT_ASR_CONFIG
from .adaptive import BackoffPolicy, LatencyTracker, suggest_chunk_interval_s
from .errors import TransportError
from .ws_transport import _STOP, _StreamTransportMixin


class StreamConnectionError(TransportError):
    """Could not establish or keep the streaming WebSocket connection."""


class AsrStreamClient(_StreamTransportMixin):
    """Client for the ASR WebSocket streaming protocol (one transcript per chunk)."""

    # INITIALIZE THE CLIENT WITH CONFIG AND THREAD/QUEUE STATE.
    def __init__(self, config: Optional[AsrServiceConfig] = None):
        self.config = config or DEFAULT_ASR_CONFIG
        self._ws: Optional[websocket.WebSocket] = None
        self._send_queue: "queue.Queue[Any]" = queue.Queue()
        self._events: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._sender: Optional[threading.Thread] = None
        self._receiver: Optional[threading.Thread] = None
        self._running = False
        self._stop_requested = False
        self._done_seen = threading.Event()
        self._lock = threading.RLock()
        self._generation = 0
        self._link_lost = threading.Event()
        self._stop_sent = False
        self._url: Optional[str] = None
        self._reconnect_policy = BackoffPolicy(
            base_s=float(getattr(self.config, "retry_base_delay_s", 1.0)),
            cap_s=float(getattr(self.config, "retry_max_delay_s", 15.0)),
            max_amplification=float(
                getattr(self.config, "retry_max_amplification", 4.0)
            ),
        )
        # Backend-speed model (same bands as the HTTP transport): EWMA of
        # per-chunk round-trip latencies and of the real-time factor
        # (processing seconds per spoken audio second).
        self._rtf = LatencyTracker(
            alpha=float(getattr(self.config, "request_latency_alpha", 0.3))
        )
        self._pressure = LatencyTracker(
            alpha=float(getattr(self.config, "request_latency_alpha", 0.3))
        )
        # Sent-but-not-yet-acked chunks: (sent_at, audio_seconds, pcm), FIFO.
        # Doubles as the in-flight cap signal: the backend gateway processes
        # one message per session at a time, so the sender keeps at most
        # stream_max_queue_chunks chunks outstanding instead of letting the
        # socket buffers fill up and forcing spurious reconnects. The PCM
        # bytes let a failover re-send exactly what the backend never acked.
        self._inflight: Deque[Tuple[float, float, bytes]] = deque()
        self._ws_max_inflight = max(
            1, int(getattr(self.config, "stream_max_queue_chunks", 2))
        )
        # The binary chunk the sender holds in hand (dequeued, not yet on the
        # socket). Tracked so a failover can re-send it too: it is invisible
        # to both the send queue and the in-flight list while in hand.
        self._pending_send: Optional[bytes] = None
        self.dropped_chunks = 0
        self.segments_received = 0
        self.reconnects = 0
        self.clean_finish = False
        self.last_error_code: Optional[str] = None
        self.last_error_message: Optional[str] = None


    # OPENS THE STREAM WEBSOCKET.
    # Raises StreamConnectionError on failure.
    def connect(self, language: str) -> None:
        self.close()
        url = f"{self.config.ws_url}?language={language}"
        try:
            ws = websocket.create_connection(
                url,
                timeout=self.config.stream_connect_timeout_s,
                suppress_origin=True,
            )
        except Exception as err:
            raise StreamConnectionError(
                f"Could not connect to the ASR stream: {err}"
            ) from err

        try:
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
            self._rtf.reset()
            self._pressure.reset()
            self._inflight.clear()
            self._pending_send = None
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


    # RETURNS TRUE WHEN THE WEBSOCKET IS RUNNING AND CONNECTED.
    @property
    def is_connected(self) -> bool:
        with self._lock:
            return bool(self._running and self._ws is not None and self._ws.connected)


    # TRANSPORT STATUS SNAPSHOT FOR THE UI BADGES.
    def transport_status(self) -> Dict[str, Any]:
        return {"mode": "ws", "ws_healthy": bool(self.is_connected)}


    # RETURNS TRUE ONCE THE RECEIVER THREAD HAS FINISHED.
    @property
    def finished(self) -> bool:
        return self._done_seen.is_set()


    # RETURNS THE NUMBER OF AUDIO CHUNKS ACCEPTED BUT NOT YET ACKNOWLEDGED
    # (waiting in the send queue plus sent and awaiting a transcript).
    @property
    def queued_chunks(self) -> int:
        with self._lock:
            return self._send_queue.qsize() + len(self._inflight)


    # TAKES AND CLEARS ALL CHUNKS THE BACKEND NEVER ACKNOWLEDGED.
    # In-flight, in hand, and still queued — in spoken order. Used by the
    # transport failover to re-send the untranscribed audio over a backup
    # transport before this client is closed. At-most-once per successful
    # send holds: chunks already acked are NOT returned (their transcripts
    # arrived).
    def take_unacked_chunks(self) -> List[bytes]:
        with self._lock:
            chunks: List[bytes] = [
                pcm for _sent_at, _audio_s, pcm in self._inflight
            ]
            self._inflight.clear()
            in_hand = self._pending_send
            self._pending_send = None
            q = self._send_queue
        if in_hand:
            chunks.append(bytes(in_hand))
        while True:
            try:
                item = q.get_nowait()
            except queue.Empty:
                break
            if item is _STOP or item is None:
                continue
            if isinstance(item, (bytes, bytearray)):
                chunks.append(bytes(item))
        return chunks


    # RETURNS THE EWMA ROUND-TRIP LATENCY OF TRANSCRIBED CHUNKS (0 WHEN UNKNOWN).
    @property
    def avg_request_latency_s(self) -> float:
        return self._pressure.ewma_s


    # RETURNS THE EWMA REAL-TIME FACTOR: backend processing seconds per
    # spoken audio second (0 when no chunk has been acked yet). RTF < 1 means
    # the backend keeps up with live speech; RTF > 1 means it falls behind.
    @property
    def backend_rtf_s(self) -> float:
        return self._rtf.ewma_s


    # RETURNS A CHUNK-INTERVAL SUGGESTION ADAPTED TO BACKEND SPEED, OR NONE.
    # Same bands as the HTTP transport (see adaptive.suggest_chunk_interval_s):
    # a fast backend (GPU) gets shorter utterances, a struggling backend gets
    # longer ones so fewer messages pile up behind the sequential gateway.
    # The session pump applies this to the AudioSegmenter mid-recording.
    @property
    def suggested_chunk_interval_s(self) -> Optional[float]:
        return suggest_chunk_interval_s(
            rtf_ewma=self._rtf.ewma_s,
            rtf_samples=self._rtf.samples,
            base_interval_s=float(
                getattr(self.config, "stream_chunk_interval_s", 10.0)
            ),
            batch_cap_s=float(
                getattr(self.config, "stream_batch_max_seconds", 24.0)
            ),
        )


    # QUEUES ONE PCM CHUNK FOR SENDING WITHOUT DROPPING AUDIO.
    def send_chunk(self, pcm_bytes: bytes) -> bool:
        if not pcm_bytes:
            return False
        with self._lock:
            if not self._running or self._stop_requested:
                return False
            q = self._send_queue
        q.put_nowait(bytes(pcm_bytes))
        return True


    # SIGNALS END-OF-CAPTURE. THE SENDER FLUSHES PENDING CHUNKS, THEN SENDS STOP.
    def request_stop(self) -> None:
        with self._lock:
            if self._stop_requested or not self._running:
                return
            self._stop_requested = True
            q = self._send_queue
        q.put_nowait(_STOP)


    # BLOCKS UNTIL THE BACKEND SENDS DONE (OR THE CONNECTION WINDS DOWN).
    def wait_for_done(self, timeout: Optional[float] = None) -> bool:
        wait = (
            float(getattr(self.config, "stream_finalize_timeout_s", 900.0))
            if timeout is None
            else timeout
        )
        return self._done_seen.wait(wait)


    # RETURNS "DONE" ON A CLEAN FINISH, "ERROR"/"DISCONNECTED" OTHERWISE.
    def finish_status(self) -> str:
        with self._lock:
            clean = self.clean_finish
            err_code = self.last_error_code
        if clean:
            return "done"
        if err_code:
            return "error"
        return "disconnected"


    # NON-BLOCKING DRAIN OF PARSED SERVER EVENTS (FOR THE RENDER/UI THREAD).
    def poll_events(self, limit: int = 32) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        with self._lock:
            q = self._events
        for _ in range(limit):
            try:
                events.append(q.get_nowait())
            except queue.Empty:
                break
        return events


    # HARD-CLOSES THE CONNECTION AND JOINS WORKER THREADS. SAFE TO CALL TWICE.
    def close(self) -> None:
        with self._lock:
            self._generation += 1
            self._running = False
            self._stop_requested = True
            ws, self._ws = self._ws, None
            sender, self._sender = self._sender, None
            receiver, self._receiver = self._receiver, None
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