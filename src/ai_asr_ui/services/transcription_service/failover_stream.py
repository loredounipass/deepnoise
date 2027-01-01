"""Transport-failover stream: WebSocket primary, HTTP /asr backup, auto-recovery.

Presents the SAME interface as :class:`AsrStreamClient` and
:class:`HttpChunkStreamClient` (``connect``, ``send_chunk``, ``poll_events``,
``request_stop``, ``wait_for_done``, ``finish_status``, ``close``, …) so the
transcription service can drive it exactly like a plain stream client. The
failover logic lives entirely inside this wrapper:

* **Primary**: live audio streams over the WebSocket ``/stream`` endpoint.
* **Failover**: when the WebSocket link stays down for
  ``stream_failover_dead_s`` seconds, every chunk the backend never
  acknowledged (in flight, in hand, still queued) is re-sent over the HTTP
  ``/asr`` chunk transport and the session continues there — no audio lost,
  live transcripts keep flowing. The dead WebSocket client is retired
  completely (its sender would otherwise retry the in-hand chunk when the
  backend revives, duplicating audio already re-sent over HTTP).
* **Recovery**: a dedicated probe thread retries a fresh WS connect every
  ``stream_failover_probe_s`` seconds. A connected candidate publishes
  itself; once it stays up for ``stream_failover_recover_stable_s`` the
  session switches back to WS immediately (mid-recording). The old HTTP
  client is drained (its pending transcripts still arrive) and then closed.
* **Both down**: the HTTP transport's unbounded queue + circuit breaker hold
  the audio while the backend recovers; nothing is dropped by the wrapper.

Threading: the service's session pump thread calls :meth:`poll_events` (which
drives the state machine via ``_tick``) every ~50 ms; the capture thread calls
:meth:`send_chunk`; the service thread calls ``connect``/``request_stop``/
``close``. One internal RLock serializes state transitions and chunk
dispatch; sub-client close() calls (which join their threads) always happen
OUTSIDE the lock so send_chunk never stalls on them.

Single use: the service creates a fresh FailoverStream per recording.
"""

import threading
import time
from typing import Any, Callable, Dict, List, Optional

from ...config import AsrServiceConfig, DEFAULT_ASR_CONFIG
from ...transport.http_stream import HttpChunkStreamClient
from ...transport.ws_stream import AsrStreamClient, StreamConnectionError

# Bounded wait for the recovery-probe thread during close(): long enough for
# the probe to observe _closing and exit, short enough that a probe parked in
# a slow real connect never delays teardown meaningfully.
_PROBE_JOIN_TIMEOUT_S = 0.25


class FailoverStream:
    """WebSocket-primary stream with automatic HTTP failover and recovery."""

    # INITIALIZE THE FAILOVER STREAM WITH CONFIG, SHARED ASR CLIENT AND CALLBACKS.
    def __init__(
        self,
        config: Optional[AsrServiceConfig] = None,
        asr_client: Optional[Any] = None,
        *,
        ws_suppressed: bool = False,
        on_ws_down: Optional[Callable[[float], None]] = None,
        on_ws_up: Optional[Callable[[], None]] = None,
    ):
        self.config = config or DEFAULT_ASR_CONFIG
        self._asr_client = asr_client
        self._ws_suppressed = bool(ws_suppressed)
        self._on_ws_down = on_ws_down
        self._on_ws_up = on_ws_up

        self._lock = threading.RLock()
        self._mode = "none"  # "none" | "ws" | "http"
        self._ws: Optional[AsrStreamClient] = None
        self._http: Optional[HttpChunkStreamClient] = None
        self._draining: Optional[HttpChunkStreamClient] = None
        self._language = "auto"

        self._ws_down_since: Optional[float] = None
        self._ws_up_since: Optional[float] = None
        self._probe_running = False
        self._probe_thread: Optional[threading.Thread] = None
        self._closing = False
        self._stop_requested = False
        self._done_seen = threading.Event()

        self.segments_received = 0
        self.dropped_chunks = 0
        self.last_error_code: Optional[str] = None
        self.last_error_message: Optional[str] = None
        self.clean_finish = False

    # ------------------------------------------------------------------ #
    # Lifecycle                                                          #
    # ------------------------------------------------------------------ #

    # CONNECTS THE PRIMARY WEBSOCKET, FALLING BACK TO HTTP CHUNK STREAMING.
    # Raises StreamConnectionError only when BOTH transports are unavailable
    # (the service then degrades to whole-recording batch mode).
    def connect(self, language: str) -> None:
        self._language = language

        if self._ws_suppressed:
            # WS failed recently (service health memory): start on HTTP and
            # probe for WS recovery in the background.
            self._mode = "http"
            try:
                self._http = self._make_http(language)
            except Exception:
                raise StreamConnectionError(
                    "Live streaming unavailable; the HTTP backup could not start."
                )
            self._start_recovery_probe()
            return

        ws = AsrStreamClient(self.config)
        try:
            ws.connect(language)
        except StreamConnectionError:
            pass
        else:
            self._ws = ws
            self._mode = "ws"
            return

        # WS unavailable at start: continue on HTTP, retire the dead client,
        # probe for recovery in the background, and tell the service so the
        # NEXT recording skips the WS attempt while the backend is down.
        self._clean_up_ws(ws)
        try:
            self._http = self._make_http(language)
        except Exception as err:
            raise StreamConnectionError(
                f"Live streaming unavailable ({err}); no backup transport."
            ) from err
        self._mode = "http"
        self._start_recovery_probe()
        self._fire_ws_down()

    # CREATES AND CONNECTS THE HTTP BACKUP TRANSPORT (LAZY: ONLY ON NEED).
    def _make_http(self, language: str) -> HttpChunkStreamClient:
        http = HttpChunkStreamClient(config=self.config, asr_client=self._asr_client)
        try:
            http.connect(language)
        except Exception:
            _close_quietly(http)
            raise
        return http

    # STARTS THE RECOVERY-PROBE THREAD IF ONE IS NOT ALREADY RUNNING.
    # The probe retries a fresh WS connect until it succeeds, the stream is
    # closed, or the session is back on WS.
    def _start_recovery_probe(self) -> None:
        with self._lock:
            if self._probe_running or self._closing:
                return
            self._probe_running = True
            thread = threading.Thread(
                target=self._recovery_probe_loop,
                name="asr-ws-recovery-probe",
                daemon=True,
            )
            self._probe_thread = thread
        thread.start()

    # RECOVERY PROBE LOOP.
    # Publishes a connected candidate WS to self._ws; _tick's stability
    # window turns the publication into a switch-back.
    def _recovery_probe_loop(self) -> None:
        probe_interval = max(
            2.0, float(getattr(self.config, "stream_failover_probe_s", 12.0))
        )
        try:
            while True:
                with self._lock:
                    if self._stop_needed():
                        return
                candidate = AsrStreamClient(self.config)
                try:
                    candidate.connect(self._language)
                except Exception:
                    # Backend still down: retry after the probe interval.
                    _close_quietly(candidate)
                    if not self._sleep_probe_interval(probe_interval):
                        return
                    continue
                with self._lock:
                    # Re-check under the lock: close() or a mode change may
                    # have happened while connecting. A candidate that no
                    # longer fits is closed instead of leaked.
                    publish = not self._stop_needed()
                    if publish:
                        self._ws = candidate
                if not publish:
                    _close_quietly(candidate)
                return  # published (_tick switches back) or retired
        finally:
            with self._lock:
                self._probe_running = False

    # TRUE WHEN THE PROBE LOOP MUST STOP (CLOSE / STOP / ALREADY ON WS).
    # Caller holds the lock.
    def _stop_needed(self) -> bool:
        return self._closing or self._stop_requested or self._mode == "ws"

    # SLEEPS THE PROBE INTERVAL IN SMALL STEPS; FALSE MEANS "SHUT DOWN".
    def _sleep_probe_interval(self, seconds: float) -> bool:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            with self._lock:
                if self._stop_needed():
                    return False
            time.sleep(0.1)
        return True

    # CLOSES ALL TRANSPORTS. SAFE TO CALL MULTIPLE TIMES.
    def close(self) -> None:
        with self._lock:
            self._closing = True
            self._stop_requested = True
            ws, self._ws = self._ws, None
            http, self._http = self._http, None
            draining, self._draining = self._draining, None
            probe = self._probe_thread
        # Stop the recovery probe before the transports so it cannot publish
        # or spawn a fresh WS client after close. The join is bounded: if the
        # probe is parked in a slow real connect we give up waiting and let
        # the daemon finish on its own (its publish path re-checks _closing).
        if (
            probe is not None
            and probe.is_alive()
            and probe is not threading.current_thread()
        ):
            probe.join(timeout=_PROBE_JOIN_TIMEOUT_S)
        # Joins happen OUTSIDE the lock (bounded but non-zero).
        for client in (ws, http, draining):
            _close_quietly(client)
        self._done_seen.set()

    # ------------------------------------------------------------------ #
    # Stream-client interface (driven by the service session pump)       #
    # ------------------------------------------------------------------ #

    # QUEUES ONE PCM CHUNK ON THE ACTIVE TRANSPORT (NEVER BLOCKS).
    # The send happens UNDER the lock: both clients' send_chunk are
    # non-blocking queue puts, and holding the lock serializes with _tick's
    # transport switches, so a chunk can never land in a transport that is
    # being retired mid-send (which would lose it).
    def send_chunk(self, pcm_bytes: bytes) -> bool:
        with self._lock:
            if self._mode == "ws" and self._ws is not None:
                target = self._ws
            elif self._http is not None:
                target = self._http
            else:
                return False
            try:
                return bool(target.send_chunk(pcm_bytes))
            except Exception:
                return False

    # DRAINS EVENTS FROM THE ACTIVE AND DRAINING TRANSPORTS (DRIVES _TICK).
    # Events are drained BEFORE the tick so a transport that the tick is
    # about to reap (drained HTTP client) cannot have its final transcripts
    # discarded by close().
    def poll_events(self, limit: int = 32) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        with self._lock:
            active = self._ws if self._mode == "ws" else self._http
            draining = self._draining
        # Drain the older (being-drained) transport first so transcripts stay
        # roughly in spoken order across the switch.
        for client in (draining, active):
            if client is None:
                continue
            try:
                events.extend(client.poll_events(limit=limit))
            except Exception:
                pass
        self._tick()
        self._aggregate_stats()
        self._maybe_finish()
        return events

    # SIGNALS END-OF-CAPTURE; PENDING CHUNKS ON EVERY TRANSPORT FINISH.
    def request_stop(self) -> None:
        with self._lock:
            if self._stop_requested:
                return
            self._stop_requested = True
            active = self._ws if self._mode == "ws" else self._http
            draining = self._draining
        for client in (active, draining):
            if client is None:
                continue
            try:
                client.request_stop()
            except Exception:
                pass

    # BLOCKS UNTIL EVERY TRANSPORT HAS FINISHED (OR THE TIMEOUT ELAPSES).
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
            had_error = self.last_error_code is not None
            clean = self.clean_finish
        if clean and not had_error:
            return "done"
        if had_error:
            return "error"
        return "disconnected"

    @property
    def finished(self) -> bool:
        return self._done_seen.is_set()

    @property
    def stop_requested(self) -> bool:
        with self._lock:
            return self._stop_requested

    @property
    def is_connected(self) -> bool:
        with self._lock:
            client = self._ws if self._mode == "ws" else self._http
        return self._client_alive(client)

    # TOTAL BACKLOG ACROSS TRANSPORTS (ACTIVE + BEING DRAINED).
    @property
    def queued_chunks(self) -> int:
        with self._lock:
            clients = [c for c in (self._ws, self._http, self._draining) if c]
        total = 0
        for client in clients:
            try:
                total += int(client.queued_chunks)
            except Exception:
                pass
        return total

    # EWMA ROUND-TRIP LATENCY OF THE BEST-KNOWN TRANSPORT.
    @property
    def avg_request_latency_s(self) -> float:
        return self._best_latency_source().avg_request_latency_s

    # REAL-TIME FACTOR LEARNED BY THE BEST-KNOWN TRANSPORT.
    @property
    def backend_rtf_s(self) -> float:
        source = self._best_latency_source()
        try:
            return float(source.backend_rtf_s)
        except Exception:
            return 0.0

    # ADAPTIVE CHUNK-INTERVAL SUGGESTION (SAME BANDS AS THE PLAIN CLIENTS).
    @property
    def suggested_chunk_interval_s(self) -> Optional[float]:
        try:
            return self._best_latency_source().suggested_chunk_interval_s
        except Exception:
            return None

    # SNAPSHOT FOR THE UI BADGES: ACTIVE MODE + WEBSOCKET HEALTH.
    def transport_status(self) -> Dict[str, Any]:
        with self._lock:
            mode = self._mode
            ws = self._ws
        return {"mode": mode, "ws_healthy": self._client_alive(ws)}

    # ------------------------------------------------------------------ #
    # Internals                                                          #
    # ------------------------------------------------------------------ #

    # BEST AVAILABLE SOURCE FOR RTF/LATENCY/INTERVAL LEARNING (WS FIRST).
    def _best_latency_source(self):
        with self._lock:
            clients = [c for c in (self._ws, self._http, self._draining) if c]
        for client in clients:
            try:
                if float(getattr(client, "backend_rtf_s", 0.0)) > 0.0:
                    return client
            except Exception:
                continue
        return clients[0] if clients else self

    # PER-TICK STATE MACHINE: FAILOVER, RECOVERY, DRAIN CLEANUP.
    # Sub-client close() calls (which join their threads) are collected and
    # performed AFTER the lock is released so send_chunk never stalls.
    def _tick(self) -> None:
        if self._closing:
            return
        now = time.monotonic()
        retire: List[Any] = []
        with self._lock:
            if self._closing:
                return
            mode = self._mode
            ws = self._ws
            draining = self._draining

            if draining is not None:
                # The drained HTTP transport is done once every batch it
                # accepted has been released.
                try:
                    drained = int(draining.queued_chunks) <= 0
                except Exception:
                    drained = True
                if drained:
                    self._draining = None
                    retire.append(draining)

            if mode == "ws":
                # Failover also applies while the session is winding down:
                # a dead link can never deliver the pending stop, so rescuing
                # the tail onto HTTP (and forwarding the stop there) is what
                # lets the session finish instead of hanging until the
                # finalize timeout.
                if ws is not None:
                    if self._client_alive(ws):
                        self._ws_down_since = None
                    else:
                        if self._ws_down_since is None:
                            self._ws_down_since = now
                        elif now - self._ws_down_since >= float(
                            getattr(self.config, "stream_failover_dead_s", 20.0)
                        ):
                            retire.extend(self._failover_to_http_locked(now))
            elif mode == "http" and not self._stop_requested:
                # Recovery probe: a connected candidate publishes itself to
                # self._ws; the stability window switches the session back.
                if ws is not None and self._client_alive(ws):
                    if self._ws_up_since is None:
                        self._ws_up_since = now
                    elif now - self._ws_up_since >= float(
                        getattr(
                            self.config, "stream_failover_recover_stable_s", 5.0
                        )
                    ):
                        self._recover_to_ws_locked(now)
                else:
                    self._ws_up_since = None
                    if ws is not None:
                        # A published candidate dropped before the switch-
                        # back: retire it and keep probing.
                        self._ws = None
                        retire.append(ws)
                    self._start_recovery_probe()

        for client in retire:
            _close_quietly(client)

    # TRUE WHEN A SUB-CLIENT EXISTS AND REPORTS A LIVE CONNECTION.
    @staticmethod
    def _client_alive(client) -> bool:
        try:
            return bool(client is not None and client.is_connected)
        except Exception:
            return False

    # SWITCHES THE SESSION FROM WS TO HTTP, RE-SENDING UNACKED CHUNKS.
    # Caller holds the lock. Returns sub-clients the caller must close AFTER
    # releasing the lock. The dead WS client is retired completely (not
    # parked): its sender would otherwise retry the in-hand chunk when the
    # backend revives, duplicating audio already re-sent over HTTP. Recovery
    # is handled by the dedicated probe thread instead.
    def _failover_to_http_locked(self, now: float) -> List[Any]:
        ws = self._ws
        if ws is None:
            return []
        chunks: List[bytes] = []
        try:
            chunks = ws.take_unacked_chunks()
        except Exception:
            chunks = []
        http = self._http
        if http is None:
            try:
                http = self._make_http(self._language)
            except Exception:
                return []  # retry on the next tick
        for pcm in chunks:
            try:
                http.send_chunk(pcm)
            except Exception:
                pass
        if self._http is not http:
            self._http = http
        self._mode = "http"
        self._ws = None
        self._ws_down_since = None
        self._ws_up_since = None
        if self._stop_requested:
            # The session was winding down when the failover happened: the
            # dead WS could never deliver the stop. Forward it to the backup
            # so HTTP transcribes the re-sent tail and finishes, instead of
            # the session hanging until the finalize timeout.
            try:
                http.request_stop()
            except Exception:
                pass
        else:
            self._start_recovery_probe()
        self._fire_ws_down()
        return [ws]

    # SWITCHES THE SESSION BACK TO WS; THE OLD HTTP TRANSPORT IS DRAINED.
    # Caller holds the lock.
    def _recover_to_ws_locked(self, now: float) -> None:
        ws = self._ws
        http = self._http
        if ws is None:
            return
        if http is not None:
            # Keep draining its queued/in-flight transcripts, then close it.
            self._draining = http
        self._http = None
        self._mode = "ws"
        self._ws_down_since = None
        self._ws_up_since = None
        self._fire_ws_up()

    # FIRES THE WS-DOWN CALLBACK SAFELY (SERVICE HEALTH MEMORY).
    def _fire_ws_down(self) -> None:
        if self._on_ws_down is None:
            return
        try:
            self._on_ws_down(
                float(getattr(self.config, "stream_ws_retry_after_s", 30.0))
            )
        except Exception:
            pass

    # FIRES THE WS-UP CALLBACK SAFELY.
    def _fire_ws_up(self) -> None:
        if self._on_ws_up is None:
            return
        try:
            self._on_ws_up()
        except Exception:
            pass

    # MERGES SUB-CLIENT COUNTERS AND ERROR STATE.
    def _aggregate_stats(self) -> None:
        with self._lock:
            clients = [c for c in (self._ws, self._http, self._draining) if c]
        segments = 0
        dropped = 0
        error_code: Optional[str] = None
        error_message: Optional[str] = None
        clean = False
        for client in clients:
            try:
                segments += int(getattr(client, "segments_received", 0))
                dropped += int(getattr(client, "dropped_chunks", 0))
            except Exception:
                pass
            try:
                if getattr(client, "last_error_code", None):
                    error_code = client.last_error_code
                    error_message = client.last_error_message
                if getattr(client, "clean_finish", False):
                    clean = True
            except Exception:
                pass
        self.segments_received = segments
        self.dropped_chunks = dropped
        if error_code and error_code != self.last_error_code:
            self.last_error_code = error_code
            self.last_error_message = error_message
        if clean:
            self.clean_finish = True

    # SETS THE DONE EVENT WHEN STOP WAS REQUESTED AND EVERY TRANSPORT FINISHED.
    def _maybe_finish(self) -> None:
        if self._done_seen.is_set():
            return
        with self._lock:
            if not self._stop_requested:
                return
            clients = [c for c in (self._ws, self._http, self._draining) if c]
            active = self._ws if self._mode == "ws" else self._http
            draining = self._draining
        if active is None and draining is None and not clients:
            self._done_seen.set()
            return
        # Every transport that still holds work must be finished. A WS
        # candidate parked while on HTTP holds no work and is not required.
        pending = [c for c in (active, draining) if c is not None]
        for client in pending:
            try:
                if not client.finished:
                    return
            except Exception:
                return
        self._done_seen.set()

    # CLOSES ONE SUB-CLIENT WITHOUT RAISING.
    @staticmethod
    def _clean_up_ws(ws) -> None:
        _close_quietly(ws)


def _close_quietly(client) -> None:
    if client is None:
        return
    try:
        client.close()
    except Exception:
        pass