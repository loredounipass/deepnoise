"""
Ordered parallel HTTP chunk streaming client for the Whisper ASR ``/asr`` endpoint.

Same interface as :class:`AsrStreamClient` (``connect``, ``send_chunk``,
``request_stop``, ``wait_for_done``, ``poll_events``, ``finish_status``,
``close``) but backed by a pool of daemon HTTP worker threads.

Design notes
------------
* **No silent drops**: ``send_chunk`` always accepts audio while running and
  not stopped. The server spends ~23 s per request regardless of whether the
  audio is 1.5 s or 10 s, so dropping chunks lost words; queued chunks stay in
  memory until transcribed.
* **Automatic coalescing under backlog**: workers merge queued chunks (up to
  ``stream_batch_max_seconds``, safely under Whisper's 30 s window) only when
  no other worker is free to take them immediately. This multiplies effective
  throughput during continuous speech without adding latency when idle.
* **Strict spoken order**: every batch gets a FIFO sequence number; outcomes
  (transcripts, empty chunks, errors) are released in batch order even though
  HTTP requests complete out of order.
* **Generation-isolated workers**: reconnecting while old requests are in
  flight can never let an old worker mutate the new session's counters/events.
  All workers are daemon threads, so a hung request never blocks app exit.
* **Adaptive worker concurrency**: the number of ACTIVE parallel ``/asr``
  requests adapts to backend pressure (EWMA of observed round-trip times) and
  queue depth - a struggling backend is not piled on, a healthy one with a
  backlog runs at full parallelism. Gated chunks stay queued; audio is never
  dropped by throttling (``_compute_desired_workers``).
* **Circuit breaker**: after ``stream_breaker_failure_threshold`` consecutive
  transient failures, dispatch pauses (chunks keep queueing) and a single
  worker probes ``GET /health`` every ``stream_breaker_cooldown_s`` until the
  backend recovers (``_HealthBreaker``). An open breaker never stalls
  finalization: once capture has stopped, queued chunks are still attempted.
"""


from collections import deque
import queue
import threading
import time
from typing import Any, Callable, Deque, Dict, List, Optional, Tuple

from ..config import AsrServiceConfig, DEFAULT_ASR_CONFIG
from ..textutils.transcript_quality import StreamTranscriptSanitizer
from .adaptive import BackoffPolicy, LatencyTracker
from .stream_breaker import _HealthBreaker
from .stream_request import _StreamRequestMixin
from .stream_workers import _StreamWorkersMixin
from .whisper_client import WhisperAsrClient


class HttpChunkStreamClient(_StreamWorkersMixin, _StreamRequestMixin):
    """Drop-in stream client backed by ordered parallel HTTP ``/asr`` uploads."""

    def __init__(
        self,
        config: Optional[AsrServiceConfig] = None,
        asr_client: Optional[WhisperAsrClient] = None,
        *,
        health_probe: Optional[Callable[[], bool]] = None,
        clock: Optional[Callable[[], float]] = None,
    ):
        self.config = config or DEFAULT_ASR_CONFIG
        self._client = asr_client or WhisperAsrClient(config=self.config)
        # True when this client constructed the ASR client itself: close() then
        # also releases its pooled keep-alive connections (a caller-provided
        # client stays open - it is typically shared across sessions).
        self._owns_client = asr_client is None
        self._language = "auto"
        self._cv = threading.Condition(threading.Lock())
        self._pending: Deque[Tuple[bytes, float]] = deque()
        self._workers: List[threading.Thread] = []
        self._events: "queue.Queue[Dict[str, Any]]" = queue.Queue()
        self._done_seen = threading.Event()
        self._outcomes: Dict[int, Tuple[Tuple[str, Any], int]] = {}
        self._generation = 0
        self._next_batch_seq = 0
        self._next_emit_seq = 0
        self._sanitizer = StreamTranscriptSanitizer()
        # Adaptive retry backoff (exponential + jitter + overload amplification).
        # Shared across this session's workers so a struggling backend makes
        # every worker back off harder, out of phase.
        self._backoff = BackoffPolicy(
            base_s=float(getattr(self.config, "retry_base_delay_s", 1.0)),
            cap_s=float(getattr(self.config, "retry_max_delay_s", 15.0)),
            max_amplification=float(
                getattr(self.config, "retry_max_amplification", 4.0)
            ),
        )
        # Backend-pressure memory for adaptive worker concurrency. Deliberately
        # NOT reset by connect(): the backend's speed is a property of the
        # server, so a session that learned "slow" throttles the next one too
        # (same rationale as WhisperAsrClient's shared latency tracker).
        self._pressure = LatencyTracker(
            alpha=float(getattr(self.config, "request_latency_alpha", 0.3))
        )
        self._desired_workers = max(
            1, int(getattr(self.config, "stream_http_max_workers", 4))
        )
        # Circuit breaker: pauses dispatch (never drops queued chunks) while the
        # backend looks down, probing GET /health to resume. The health probe
        # and the clock are injectable for deterministic tests.
        if health_probe is not None:
            self._breaker_health = health_probe
        else:
            def breaker_health() -> bool:
                probe = getattr(self._client, "health", None)
                if not callable(probe):
                    # No health endpoint available: never block dispatch.
                    return True
                try:
                    return bool(probe())
                except Exception:
                    return False
            self._breaker_health = breaker_health
        self._breaker = _HealthBreaker(
            failure_threshold=int(
                getattr(self.config, "stream_breaker_failure_threshold", 5)
            ),
            cooldown_s=float(getattr(self.config, "stream_breaker_cooldown_s", 5.0)),
            health=self._breaker_health,
            clock=clock or time.monotonic,
        )
        self._in_flight = 0
        self._seq = 0
        self._emitted_chunks = 0
        self._running = False
        self._closing = False
        self._stop_requested = False
        self._done_emitted = False
        self._had_error = False

        # Diagnostics (parity with AsrStreamClient).
        self.dropped_chunks = 0
        self.segments_received = 0
        self.clean_finish = False
        self.last_error_code: Optional[str] = None
        self.last_error_message: Optional[str] = None

    # -- lifecycle ----------------------------------------------------------

    def connect(self, language: str) -> None:
        """Starts a fresh worker pool for ``language`` (idempotent reset)."""
        with self._cv:
            if self._workers or self._running:
                # Detach any previous generation immediately; its daemon
                # workers observe the generation mismatch and exit on return.
                self._generation += 1
                self._running = False
                self._closing = True
                self._cv.notify_all()
            self._language = language
            self._pending.clear()
            self._outcomes.clear()
            self._drain_events()
            self._next_batch_seq = 0
            self._next_emit_seq = 0
            self._sanitizer.reset()
            self._backoff.reset()
            self._breaker.reset()
            self._desired_workers = max(
                1, int(getattr(self.config, "stream_http_max_workers", 4))
            )
            self._in_flight = 0
            self._seq = 0
            self._emitted_chunks = 0
            self._running = True
            self._closing = False
            self._stop_requested = False
            self._done_emitted = False
            self._had_error = False
            self._done_seen.clear()
            self._generation += 1
            generation = self._generation
            self.clean_finish = False
            self.last_error_code = None
            self.last_error_message = None
            self.segments_received = 0
            self.dropped_chunks = 0
            workers = max(1, int(getattr(self.config, "stream_http_max_workers", 4)))
            self._workers = [
                threading.Thread(
                    target=self._worker_loop,
                    args=(generation,),
                    name=f"asr-http-worker-{generation}-{i}",
                    daemon=True,
                )
                for i in range(workers)
            ]
            for thread in self._workers:
                thread.start()

    @property
    def is_connected(self) -> bool:
        with self._cv:
            return self._running and not self._closing

    @property
    def finished(self) -> bool:
        return self._done_seen.is_set()

    @property
    def stop_requested(self) -> bool:
        with self._cv:
            return self._stop_requested

    @property
    def queued_chunks(self) -> int:
        """Chunks accepted but not yet released (queued, in-flight or pending)."""
        with self._cv:
            return max(0, self._seq - self._emitted_chunks)

    @property
    def _bytes_per_second(self) -> int:
        return max(
            1,
            int(self.config.sample_rate_hz)
            * int(self.config.channels)
            * int(self.config.sample_width_bytes),
        )

    # -- data plane ---------------------------------------------------------

    def send_chunk(self, pcm_bytes: bytes) -> bool:
        """Accepts one PCM16 chunk for transcription (never blocks on HTTP)."""
        if not pcm_bytes:
            return False
        with self._cv:
            if not self._running or self._closing or self._stop_requested:
                return False
            duration = len(pcm_bytes) / float(self._bytes_per_second)
            self._pending.append((bytes(pcm_bytes), duration))
            self._seq += 1
            self._cv.notify()
            return True

    def request_stop(self) -> None:
        """Signals end-of-capture; all queued chunks still finish and emit."""
        with self._cv:
            if self._stop_requested:
                return
            self._stop_requested = True
            self._maybe_finish_locked()
            self._cv.notify_all()

    def wait_for_done(self, timeout: Optional[float] = None) -> bool:
        wait = (
            float(getattr(self.config, "stream_finalize_timeout_s", 900.0))
            if timeout is None
            else timeout
        )
        return self._done_seen.wait(wait)

    def finish_status(self) -> str:
        if self.clean_finish:
            return "done"
        if self.last_error_code:
            return "error"
        return "disconnected"

    def poll_events(self, limit: int = 32) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        for _ in range(limit):
            try:
                events.append(self._events.get_nowait())
            except queue.Empty:
                break
        return events

    def _drain_events(self) -> None:
        while True:
            try:
                self._events.get_nowait()
            except queue.Empty:
                break

    def close(self) -> None:
        """Detaches workers immediately; in-flight daemon requests are abandoned."""
        with self._cv:
            self._generation += 1
            self._closing = True
            self._running = False
            self._pending.clear()
            self._outcomes.clear()
            self._drain_events()
            self._done_seen.set()
            self._cv.notify_all()
            workers, self._workers = self._workers, []
        # Workers blocked on the condition exit immediately; those inside an
        # HTTP request are daemon threads and finish on their own later. Use a
        # shared short deadline so close() stays non-blocking even with a hung
        # backend / many sessions.
        deadline = time.monotonic() + 0.1
        for thread in workers:
            if not thread.is_alive() or thread is threading.current_thread():
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            thread.join(timeout=remaining)
        if self._owns_client:
            # Release the pooled keep-alive sockets this client constructed.
            # Abandoned daemon workers may still finish; late pool returns are
            # closed immediately once the pool is marked closed.
            try:
                self._client.close()
            except Exception:
                pass

    # -- ordered collector logic (runs under self._cv) ----------------------

    def _maybe_finish_locked(self) -> None:
        if (
            self._stop_requested
            and not self._closing
            and not self._done_emitted
            and not self._pending
            and self._in_flight == 0
            and self._next_emit_seq == self._next_batch_seq
        ):
            self._done_emitted = True
            self.clean_finish = not (
                self._had_error and self.segments_received == 0
            )
            self._events.put(
                {"type": "done", "segments": self.segments_received}
            )
            self._done_seen.set()
            self._running = False
            self._cv.notify_all()
