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

    # INITIALIZE THE BREAKER WITH THRESHOLD, COOLDOWN AND HEALTH CALLABLE.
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


    # RETURNS THE CURRENT BREAKER STATE (CLOSED/OPEN/HALF_OPEN).
    @property
    def state(self) -> str:
        with self._lock:
            return self._state


    # RETURNS THE NUMBER OF CONSECUTIVE FAILURES.
    @property
    def consecutive_failures(self) -> int:
        with self._lock:
            return self._failures


    # RESETS THE BREAKER TO CLOSED STATE.
    def reset(self) -> None:
        with self._lock:
            self._state = "closed"
            self._failures = 0
            self._opened_at = 0.0


    # RECORDS A SUCCESS (RESET FAILURES, CLOSE THE BREAKER).
    def record_success(self) -> None:
        with self._lock:
            self._failures = 0
            self._state = "closed"


    # RECORDS A FAILURE (MAY TRIP OR REOPEN THE BREAKER).
    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._state == "half_open":
                self._state = "open"
                self._opened_at = self._clock()
            elif self._state == "closed" and self._failures >= self._threshold:
                self._state = "open"
                self._opened_at = self._clock()


    # RETURNS TRUE WHEN DISPATCH IS ALLOWED (BREAKER CLOSED).
    def allow_dispatch(self) -> bool:
        with self._lock:
            return self._state == "closed"


    # CLAIMS THE RIGHT TO PROBE /HEALTH: OPEN -> HALF_OPEN.
    def try_begin_probe(self) -> bool:
        with self._lock:
            if self._state != "open":
                return False
            if self._clock() < self._opened_at + self._cooldown_s:
                return False
            self._state = "half_open"
            return True


    # FINISHES A HEALTH PROBE (CLOSE ON HEALTHY, REOPEN ON FAILURE).
    def finish_probe(self, healthy: bool) -> None:
        with self._lock:
            if healthy:
                self._state = "closed"
                self._failures = 0
            else:
                self._state = "open"
                self._opened_at = self._clock()