"""
Circuit breaker that pauses ``/asr`` dispatch while the backend looks down.

Split out of ``http_stream`` so the state machine lives on its own; the stream
client imports it and re-exports the name for backwards compatibility.
"""


import threading
import time
from typing import Callable


class _HealthBreaker:
    """Circuit breaker that pauses ``/asr`` dispatch while the backend looks down.

    States: ``closed`` (normal) -> ``open`` (dispatch paused; queued chunks are
    kept, never dropped) -> ``half_open`` (one worker probes ``GET /health``)
    -> ``closed`` when the probe succeeds, or back to ``open`` with a fresh
    cooldown when it fails. Consecutive transient failures at or above
    ``failure_threshold`` trip the breaker; a success resets the counter.

    The clock and the health callable are injected so the state machine is
    deterministically unit-testable; the default health callable delegates to
    :meth:`WhisperAsrClient.health`. All transitions happen under an internal
    lock, and the health probe itself is ALWAYS run outside the stream client's
    condition lock (see :meth:`HttpChunkStreamClient._acquire_batch`).
    """

    def __init__(
        self,
        failure_threshold: int,
        cooldown_s: float,
        health: Callable[[], bool],
        clock: Callable[[], float] = time.monotonic,
    ):
        self._lock = threading.Lock()
        self._threshold = max(1, int(failure_threshold))
        self._cooldown_s = max(0.0, float(cooldown_s))
        self._health = health
        self._clock = clock
        self._state = "closed"
        self._failures = 0
        self._opened_at = 0.0

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    @property
    def consecutive_failures(self) -> int:
        with self._lock:
            return self._failures

    def reset(self) -> None:
        with self._lock:
            self._state = "closed"
            self._failures = 0
            self._opened_at = 0.0

    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._state = "closed"

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._state == "half_open":
                # A half-open trial request failed: reopen with a fresh cooldown.
                self._state = "open"
                self._opened_at = self._clock()
            elif self._state == "closed" and self._failures >= self._threshold:
                self._state = "open"
                self._opened_at = self._clock()

    def allow_dispatch(self) -> bool:
        with self._lock:
            return self._state == "closed"

    def try_begin_probe(self) -> bool:
        """Claims the right to probe ``/health``: ``open`` -> ``half_open``.

        Returns True for exactly one worker once the cooldown has elapsed;
        other workers keep waiting. The caller MUST finish with
        :meth:`finish_probe` (its own lock is released before the probe runs).
        """
        with self._lock:
            if self._state != "open":
                return False
            if self._clock() < self._opened_at + self._cooldown_s:
                return False
            self._state = "half_open"
            return True

    def finish_probe(self, healthy: bool) -> None:
        with self._lock:
            if healthy:
                self._state = "closed"
                self._failures = 0
            else:
                self._state = "open"
                self._opened_at = self._clock()
