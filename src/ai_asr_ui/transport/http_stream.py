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
from .adaptive import BackoffPolicy, LatencyTracker, suggest_chunk_interval_s
from .stream_breaker import _HealthBreaker
from .stream_request import _StreamRequestMixin
from .stream_workers import _StreamWorkersMixin
from .whisper_client import WhisperAsrClient


class HttpChunkStreamClient(_StreamWorkersMixin, _StreamRequestMixin):
    """Drop-in stream client backed by ordered parallel HTTP ``/asr`` uploads."""

    # INITIALIZE THE CLIENT WITH CONFIG, ASR CLIENT AND OPTIONAL PROBE/CLOCK.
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
        self._backoff = BackoffPolicy(
            base_s=float(getattr(self.config, "retry_base_delay_s", 1.0)),
            cap_s=float(getattr(self.config, "retry_max_delay_s", 15.0)),
            max_amplification=float(
                getattr(self.config, "retry_max_amplification", 4.0)
            ),
        )
        self._pressure = LatencyTracker(
            alpha=float(getattr(self.config, "request_latency_alpha", 0.3))
        )
        # EWMA of the backend's real-time factor (processing seconds per
        # spoken audio second), used to suggest adaptive chunk intervals.
        self._rtf = LatencyTracker(
            alpha=float(getattr(self.config, "request_latency_alpha", 0.3))
        )
        self._desired_workers = max(
            1, int(getattr(self.config, "stream_http_max_workers", 4))
        )
        if health_probe is not None:
            self._breaker_health = health_probe
        else:
            def breaker_health() -> bool:
                probe = getattr(self._client, "health", None)
                if not callable(probe):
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

        self.dropped_chunks = 0
        self.segments_received = 0
        self.clean_finish = False
        self.last_error_code: Optional[str] = None
        self.last_error_message: Optional[str] = None


    # STARTS A FRESH WORKER POOL FOR LANGUAGE (IDEMPOTENT RESET).
    def connect(self, language: str) -> None:
        with self._cv:
            if self._workers or self._running:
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
            self._rtf.reset()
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


    # RETURNS TRUE WHEN THE CLIENT IS RUNNING AND NOT CLOSING.
    @property
    def is_connected(self) -> bool:
        with self._cv:
            return self._running and not self._closing


    # RETURNS TRUE WHEN THE DONE EVENT HAS BEEN SET.
    @property
    def finished(self) -> bool:
        return self._done_seen.is_set()


    # RETURNS TRUE WHEN STOP HAS BEEN REQUESTED.
    @property
    def stop_requested(self) -> bool:
        with self._cv:
            return self._stop_requested


    # RETURNS THE NUMBER OF CHUNKS ACCEPTED BUT NOT YET RELEASED.
    @property
    def queued_chunks(self) -> int:
        with self._cv:
            return max(0, self._seq - self._emitted_chunks)


    # TRANSPORT STATUS SNAPSHOT FOR THE UI BADGES.
    def transport_status(self) -> Dict[str, Any]:
        return {"mode": "http", "ws_healthy": False}


    # RETURNS THE EWMA ROUND-TRIP LATENCY OF /ASR REQUESTS (0 WHEN UNKNOWN).
    @property
    def avg_request_latency_s(self) -> float:
        return self._pressure.ewma_s


    # RETURNS THE EWMA REAL-TIME FACTOR: backend processing seconds per
    # spoken audio second (0 when no sample has completed yet). RTF < 1 means
    # the backend keeps up with live speech; RTF > 1 means it falls behind.
    @property
    def backend_rtf_s(self) -> float:
        return self._rtf.ewma_s


    # RETURNS A CHUNK-INTERVAL SUGGESTION ADAPTED TO BACKEND SPEED, OR NONE.
    # A fast backend (low RTF, e.g. GPU) gets shorter, more responsive
    # chunks; a struggling backend (RTF > 1) gets longer chunks so fewer
    # requests pile up (coalescing merges the rest). Returns None in the
    # healthy middle band and before enough samples exist, meaning "keep the
    # configured stream_chunk_interval_s".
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


    # RETURNS THE BYTES-PER-SECOND FOR THE CONFIGURED AUDIO FORMAT.
    @property
    def _bytes_per_second(self) -> int:
        return max(
            1,
            int(self.config.sample_rate_hz)
            * int(self.config.channels)
            * int(self.config.sample_width_bytes),
        )


    # ACCEPTS ONE PCM16 CHUNK FOR TRANSCRIPTION (NEVER BLOCKS ON HTTP).
    def send_chunk(self, pcm_bytes: bytes) -> bool:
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


    # SIGNALS END-OF-CAPTURE; ALL QUEUED CHUNKS STILL FINISH AND EMIT.
    def request_stop(self) -> None:
        with self._cv:
            if self._stop_requested:
                return
            self._stop_requested = True
            self._maybe_finish_locked()
            self._cv.notify_all()


    # WAITS UNTIL THE SESSION IS DONE OR THE TIMEOUT ELAPSES.
    def wait_for_done(self, timeout: Optional[float] = None) -> bool:
        wait = (
            float(getattr(self.config, "stream_finalize_timeout_s", 900.0))
            if timeout is None
            else timeout
        )
        return self._done_seen.wait(wait)


    # RETURNS THE FINISH STATUS ("DONE"/"ERROR"/"DISCONNECTED").
    def finish_status(self) -> str:
        if self.clean_finish:
            return "done"
        if self.last_error_code:
            return "error"
        return "disconnected"


    # POPS UP TO LIMIT PENDING EVENTS.
    def poll_events(self, limit: int = 32) -> List[Dict[str, Any]]:
        events: List[Dict[str, Any]] = []
        for _ in range(limit):
            try:
                events.append(self._events.get_nowait())
            except queue.Empty:
                break
        return events


    # DISCARDS ALL PENDING EVENTS.
    def _drain_events(self) -> None:
        while True:
            try:
                self._events.get_nowait()
            except queue.Empty:
                break


    # DETACHES WORKERS IMMEDIATELY; IN-FLIGHT DAEMON REQUESTS ARE ABANDONED.
    def close(self) -> None:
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
        deadline = time.monotonic() + 0.1
        for thread in workers:
            if not thread.is_alive() or thread is threading.current_thread():
                continue
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            thread.join(timeout=remaining)
        if self._owns_client:
            try:
                self._client.close()
            except Exception:
                pass


    # EMITS THE DONE EVENT WHEN ALL CHUNKS ARE FINISHED (LOCKED).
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