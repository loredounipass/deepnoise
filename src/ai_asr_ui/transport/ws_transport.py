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

_STOP = object()


class _StreamTransportMixin:
    """Sender / receiver thread methods (mixed into AsrStreamClient)."""

    # SENDS DATA OVER THE WEBSOCKET WITH THE CORRECT OPCODE (BINARY VS TEXT).
    def _safe_send(self, ws, data: Any) -> bool:
        if ws is None:
            return False
        try:
            if isinstance(data, (bytes, bytearray)):
                ws.send(data, opcode=websocket.ABNF.OPCODE_BINARY)
            else:
                ws.send(data)
            return True
        except Exception:
            return False


    # REMEMBERS A SUCCESSFULLY SENT CHUNK FOR RTF MEASUREMENT AND THE
    # IN-FLIGHT CAP. The backend gateway transcribes one message per session
    # at a time, so keeping only a couple of chunks outstanding avoids
    # filling the socket buffers (which would force spurious reconnects on
    # slow backends); overflow simply waits in the unbounded send queue.
    # The PCM bytes are kept alongside the timing so a failover can re-send
    # exactly the chunks the backend never acknowledged.
    def _track_chunk_sent(self, pcm_bytes: bytes) -> None:
        bps = max(
            1,
            int(self.config.sample_rate_hz)
            * int(self.config.channels)
            * int(self.config.sample_width_bytes),
        )
        with self._lock:
            self._inflight.append(
                (time.monotonic(), len(pcm_bytes) / float(bps), bytes(pcm_bytes))
            )


    # WAITS UNTIL FEWER THAN N CHUNKS ARE OUTSTANDING.
    # Returns False when the generation is stale or the link dropped while
    # waiting (the sender then reconnects and retries the same chunk).
    def _wait_inflight_slot(self, generation: int) -> bool:
        while True:
            with self._lock:
                if generation != self._generation or not self._running:
                    return False
                if len(self._inflight) < self._ws_max_inflight:
                    return True
                if self._link_lost.is_set():
                    return False
            time.sleep(0.05)


    # POPS THE OLDEST OUTSTANDING CHUNK AND LEARNS THE BACKEND'S SPEED.
    # Measured from the round-trip. Called when a transcript (or per-chunk
    # error) arrives: the gateway consumes one message per event, FIFO.
    def _observe_chunk_result(self) -> None:
        with self._lock:
            if not self._inflight:
                return
            sent_at, audio_s, _pcm = self._inflight.popleft()
        elapsed = time.monotonic() - sent_at
        self._pressure.observe(elapsed)
        if audio_s > 0:
            self._rtf.observe(elapsed / float(audio_s))


    # SENDS QUEUED CHUNKS; RECONNECTS WITH BACKOFF WHEN THE LINK DROPS.
    def _sender_loop(self, generation: int, ws, send_queue) -> None:
        current = None
        try:
            while True:
                with self._lock:
                    if generation != self._generation or not self._running:
                        return
                    stop_requested = self._stop_requested
                if current is None and self._link_lost.is_set():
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
                            current = _STOP
                            self._link_lost.clear()
                            ws = self._reconnect(generation, ws)
                            if ws is None:
                                return
                            continue
                        continue
                    if current is not _STOP:
                        # Remember the in-hand chunk so a failover can
                        # re-send it if it never reaches the socket.
                        with self._lock:
                            self._pending_send = current
                if self._link_lost.is_set():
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
                # Keep at most _ws_max_inflight chunks outstanding so a slow
                # backend never overflows the socket buffers mid-send.
                if not self._wait_inflight_slot(generation):
                    with self._lock:
                        stale = (
                            generation != self._generation
                            or not self._running
                        )
                    if stale:
                        return
                    self._link_lost.clear()
                    ws = self._reconnect(generation, ws)
                    if ws is None:
                        return
                    continue
                if not self._safe_send(ws, current):
                    self._link_lost.clear()
                    ws = self._reconnect(generation, ws)
                    if ws is None:
                        return
                    continue
                self._track_chunk_sent(current)
                with self._lock:
                    self._pending_send = None
                current = None
        finally:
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


    # SENDS THE ORDERED {"TYPE": "STOP"} MARKER; RECORDS SUCCESS.
    def _send_stop(self, ws) -> bool:
        if self._safe_send(ws, json.dumps({"type": "stop"})):
            with self._lock:
                self._stop_sent = True
            return True
        return False


    # RE-ESTABLISHES THE STREAM WEBSOCKET WITH ADAPTIVE BACKOFF.
    def _reconnect(self, generation: int, ws):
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
                    new_ws.settimeout(0.5)
                except Exception:
                    pass
            except Exception:
                self._reconnect_policy.record_failure()
                attempt += 1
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
                # Chunks sent on the previous connection are never re-sent,
                # so their transcripts can no longer arrive: drop the stale
                # in-flight bookkeeping instead of mis-pairing later acks.
                self._inflight.clear()
                receiver = threading.Thread(
                    target=self._receiver_loop,
                    args=(generation, new_ws),
                    name="asr-ws-receiver",
                    daemon=True,
                )
                self._receiver = receiver
            receiver.start()
            return new_ws


    # RECORDS A MID-STREAM CONNECTION DROP OBSERVED BY THE RECEIVER.
    def _flag_link_lost(self, generation: int, ws) -> bool:
        with self._lock:
            if generation != self._generation:
                return True
            # A receiver whose socket is no longer the current one belongs to
            # a SUPERSEDED connection (a reconnect already replaced it). It is
            # a zombie: it must never end the session — not even when a stop
            # was already sent on the newer connection. Without this priority
            # the zombie's finally would set _done_seen without clean_finish
            # and race the legit "done" of the live receiver ("disconnected").
            if ws is not None and self._ws is not ws:
                return True
            if self._stop_sent:
                return False
            self._link_lost.set()
            return True


    # RECEIVER LOOP: READS MESSAGES, EMITS EVENTS, HANDLES DONE/ERROR.
    def _receiver_loop(self, generation: int, ws) -> None:
        reconnect_pending = False
        try:
            while True:
                with self._lock:
                    if generation != self._generation or not self._running:
                        return
                try:
                    message = ws.recv()
                except websocket.WebSocketTimeoutException:
                    continue
                except Exception:
                    reconnect_pending = self._flag_link_lost(generation, ws)
                    break
                if message is None:
                    reconnect_pending = self._flag_link_lost(generation, ws)
                    break
                if isinstance(message, bytes):
                    continue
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
                        self._observe_chunk_result()
                    elif etype == "done":
                        self.clean_finish = True
                        self._done_seen.set()
                        return
                    elif etype == "error":
                        self.last_error_code = event.get("code")
                        self.last_error_message = event.get("message")
                        # A per-chunk error means the gateway consumed one
                        # message without a transcript (it then continues);
                        # session-level errors close the link, and the
                        # reconnect path clears the in-flight state anyway.
                        self._observe_chunk_result()
        finally:
            with self._lock:
                if generation == self._generation and not reconnect_pending:
                    self._running = False
                    self._done_seen.set()