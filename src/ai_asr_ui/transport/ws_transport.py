"""
WebSocket sender / receiver thread methods for the streaming client.

Mixin for :class:`AsrStreamClient`: the sender loop (with reconnect + resume),
the receiver loop, link-loss flagging and safe framed sends. The ``_STOP``
sentinel lives here so both this mixin and the client module share one object
without a circular import.
"""


import json
import queue
import threading
import time
from typing import Any

import websocket  # websocket-client

# Sentinel queued to request an ordered {"type": "stop"} after pending chunks.
_STOP = object()


class _StreamTransportMixin:
    """Sender / receiver thread methods (mixed into AsrStreamClient)."""

    def _safe_send(self, ws, data: Any) -> bool:
        if ws is None:
            return False
        try:
            # websocket-client defaults to the TEXT opcode regardless of payload
            # type, so binary PCM MUST be sent with OPCODE_BINARY explicitly -
            # otherwise the server tries to UTF-8-decode the audio and drops the
            # connection. Text control frames ({"type":"stop"}) use the default.
            if isinstance(data, (bytes, bytearray)):
                ws.send(data, opcode=websocket.ABNF.OPCODE_BINARY)
            else:
                ws.send(data)
            return True
        except Exception:
            return False

    def _sender_loop(self, generation: int, ws, send_queue) -> None:
        """Sends queued chunks; reconnects with backoff when the link drops.

        Resume guarantee: chunks are removed from the queue only to be sent;
        a chunk whose send FAILS is kept (``current``) and retried on the new
        connection, and chunks still in the queue are untouched, so no spoken
        audio is ever dropped. Audio already sent successfully is never
        re-sent; only the single failed chunk may reach the backend twice if
        the socket broke after the server received it (documented trade-off:
        one duplicate transcription beats losing the utterance).
        """
        current = None  # dequeued, not yet confirmed
        try:
            while True:
                with self._lock:
                    if generation != self._generation or not self._running:
                        return
                    stop_requested = self._stop_requested
                if current is None and self._link_lost.is_set():
                    # The receiver flagged a mid-stream drop: reconnect first,
                    # then keep serving the same (intact) send queue.
                    self._link_lost.clear()
                    ws = self._reconnect(generation, ws)
                    if ws is None:
                        return
                    continue
                if current is None:
                    try:
                        current = send_queue.get(timeout=0.25)
                    except queue.Empty:
                        if stop_requested and send_queue.empty():
                            if self._send_stop(ws):
                                return
                            # Stop delivery failed: keep it and reconnect so it
                            # can be retried on a fresh connection.
                            current = _STOP
                            self._link_lost.clear()
                            ws = self._reconnect(generation, ws)
                            if ws is None:
                                return
                            continue
                        continue
                if self._link_lost.is_set():
                    # Link died while this chunk was in hand: reconnect, then
                    # retry the SAME chunk (it was never confirmed sent).
                    self._link_lost.clear()
                    ws = self._reconnect(generation, ws)
                    if ws is None:
                        return
                if current is _STOP:
                    if self._send_stop(ws):
                        return
                    self._link_lost.clear()
                    ws = self._reconnect(generation, ws)
                    if ws is None:
                        return
                    continue
                if not self._safe_send(ws, current):
                    # Send failed: keep the chunk for the reconnect retry.
                    self._link_lost.clear()
                    ws = self._reconnect(generation, ws)
                    if ws is None:
                        return
                    continue
                current = None
        finally:
            # Safety net: an unexpected sender exit while the session still
            # looks alive must not hang wait_for_done forever (the reconnect
            # path only returns None when the session was closed/superseded,
            # which the guards below exclude).
            with self._lock:
                if (
                    generation == self._generation
                    and self._running
                    and not self._stop_sent
                    and not self._done_seen.is_set()
                ):
                    self.last_error_code = self.last_error_code or (
                        "stream_sender_failed"
                    )
                    self._running = False
                    self._done_seen.set()

    def _send_stop(self, ws) -> bool:
        """Sends the ordered {"type": "stop"} marker; records success."""
        if self._safe_send(ws, json.dumps({"type": "stop"})):
            with self._lock:
                self._stop_sent = True
            return True
        return False

    def _reconnect(self, generation: int, ws):
        """Re-establishes the stream WebSocket with adaptive backoff.

        Returns the new socket, or None when the session was closed or
        superseded (generation changed) - the caller must then exit. The send
        queue is deliberately NOT replaced: queued chunks survive the reconnect.
        A fresh receiver thread is started for the new socket under the same
        generation; the old receiver already exited on the dropped socket.
        """
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        with self._lock:
            if generation != self._generation or not self._running:
                return None
            self._ws = None
        url = self._url
        attempt = 0
        while True:
            with self._lock:
                if generation != self._generation or not self._running:
                    return None
                if url is None:
                    return None
            try:
                new_ws = websocket.create_connection(
                    url,
                    timeout=self.config.stream_connect_timeout_s,
                    suppress_origin=True,
                )
                try:
                    # Short socket timeout lets the receiver observe close
                    # promptly (same as the initial connect).
                    new_ws.settimeout(0.5)
                except Exception:
                    pass
            except Exception:
                self._reconnect_policy.record_failure()
                attempt += 1
                # Cancellable sleep: a close()/generation change interrupts the
                # backoff wait promptly instead of blocking thread joins.
                deadline = time.monotonic() + self._reconnect_policy.next_delay(attempt)
                while time.monotonic() < deadline:
                    with self._lock:
                        if generation != self._generation or not self._running:
                            return None
                    time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))
                continue
            self._reconnect_policy.record_success()
            with self._lock:
                if generation != self._generation or not self._running:
                    try:
                        new_ws.close()
                    except Exception:
                        pass
                    return None
                self._ws = new_ws
                self.reconnects += 1
                receiver = threading.Thread(
                    target=self._receiver_loop,
                    args=(generation, new_ws),
                    name="asr-ws-receiver",
                    daemon=True,
                )
                self._receiver = receiver
            receiver.start()
            return new_ws

    def _flag_link_lost(self, generation: int, ws) -> bool:
        """Records a mid-stream connection drop observed by the receiver.

        Returns True when the session should SURVIVE for the sender to
        reconnect (mid-stream), False when it should wind down (the stop marker
        was already delivered - a new connection could not recover the pending
        ``done`` - or the generation is stale). The decision is returned to the
        calling receiver, which stores it in a thread-local flag so a stale
        receiver can never tear down a newer connection in its ``finally``.

        The socket identity check suppresses STALE drops: a receiver whose
        socket was already replaced by a reconnect must not re-trigger one
        (otherwise a late flag from the old socket would force a needless
        second reconnect of the healthy new socket).
        """
        with self._lock:
            if generation != self._generation:
                return True  # stale thread: touch no state; it exits anyway
            if self._stop_sent:
                return False
            if ws is not None and self._ws is not ws:
                return True  # superseded socket: the sender owns the new one
            self._link_lost.set()
            return True

    def _receiver_loop(self, generation: int, ws) -> None:
        # Thread-local decision: True when this receiver's drop left the
        # session alive for the sender to reconnect (then the finally block
        # must NOT tear the session down - even if the sender already
        # reconnected and cleared _link_lost by the time we get here).
        reconnect_pending = False
        try:
            while True:
                with self._lock:
                    if generation != self._generation or not self._running:
                        return
                try:
                    message = ws.recv()
                except websocket.WebSocketTimeoutException:
                    continue  # periodic wake-up to re-check _running
                except Exception:
                    reconnect_pending = self._flag_link_lost(generation, ws)
                    break
                if message is None:
                    # Connection closed by peer (e.g. the ~40s WS keepalive):
                    # mid-stream this is a drop the sender must reconnect for.
                    reconnect_pending = self._flag_link_lost(generation, ws)
                    break
                if isinstance(message, bytes):
                    continue  # the server only sends text events
                try:
                    event = json.loads(message)
                except (json.JSONDecodeError, ValueError):
                    continue
                if not isinstance(event, dict):
                    continue
                etype = event.get("type")
                with self._lock:
                    if generation != self._generation:
                        return
                    self._events.put(event)
                    if etype == "transcript":
                        self.segments_received += 1
                    elif etype == "done":
                        self.clean_finish = True
                        self._done_seen.set()
                        return
                    elif etype == "error":
                        # Record the protocol error code (e.g. "overloaded",
                        # "transcription_failed"). "transcription_failed" does
                        # NOT close the session, so we keep reading; other codes
                        # may be followed by a server-initiated close.
                        self.last_error_code = event.get("code")
                        self.last_error_message = event.get("message")
        finally:
            # Guarantee waiters never hang if the connection drops: stop the
            # session and release waiters. clean_finish stays False in that
            # case. Never touch a newer generation's state after a reconnect,
            # and never tear down a session the sender is reconnecting for.
            with self._lock:
                if generation == self._generation and not reconnect_pending:
                    self._running = False
                    self._done_seen.set()
