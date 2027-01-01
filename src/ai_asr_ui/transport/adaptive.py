"""
Adaptive timing primitives for the ASR transport layer.

The Whisper backend's per-request latency is not constant: it depends on the
server load, the audio length and (on CPU-only Codespaces boxes) is dominated by
a large fixed overhead (~20 s even for a 1 s clip). A single fixed timeout is
therefore either too tight - spuriously aborting slow-but-healthy requests and
losing spoken audio - or too loose - holding a genuinely stuck request far
longer than necessary.

This module provides two small, thread-safe, dependency-free primitives:

* :class:`LatencyTracker` - an exponentially-weighted moving average of observed
  round-trip latencies used to *predict* a per-request timeout that adapts to
  the backend's real speed and to the length of the audio being uploaded.
* :class:`BackoffPolicy` - exponential retry backoff with jitter and an
  overload-amplification factor, so concurrent workers back off harder (and
  out of phase) while the backend is struggling, and reset promptly once it
  recovers.

Both are pure logic (no networking) and accept injected parameters so they are
deterministically unit-testable.
"""

import random
import threading
from typing import Optional


class LatencyTracker:
    """Thread-safe EWMA of server round-trip latencies + timeout prediction.

    The tracker learns the backend's typical latency and, given the duration of
    the audio about to be uploaded, predicts a bounded timeout. It also records
    *censored* observations when a request times out (all we know is that it ran
    at least that long), so a backend that is progressively slower grows the
    predicted timeout toward the configured ceiling instead of retrying forever
    with an unrealistically short deadline.
    """

    # INITIALIZE THE TRACKER WITH AN EWMA SMOOTHING FACTOR.
    def __init__(self, alpha: float = 0.3):
        self._lock = threading.Lock()
        self._alpha = min(1.0, max(0.01, float(alpha)))
        self._ewma_s = 0.0
        self._samples = 0
        self._max_s = 0.0


    # RETURNS THE NUMBER OF RECORDED LATENCY SAMPLES.
    @property
    def samples(self) -> int:
        with self._lock:
            return self._samples


    # RETURNS THE CURRENT EWMA LATENCY IN SECONDS.
    @property
    def ewma_s(self) -> float:
        with self._lock:
            return self._ewma_s


    # RETURNS THE MAXIMUM OBSERVED LATENCY IN SECONDS.
    @property
    def max_s(self) -> float:
        with self._lock:
            return self._max_s


    # CLEARS ALL LEARNED STATE (E.G. AT THE START OF A NEW SESSION).
    def reset(self) -> None:
        with self._lock:
            self._ewma_s = 0.0
            self._samples = 0
            self._max_s = 0.0


    # RECORDS A COMPLETED (NON-TIMED-OUT) ROUND-TRIP IN SECONDS.
    def observe(self, elapsed_s: float) -> None:
        self._record(max(0.0, float(elapsed_s)))


    # RECORDS A CENSORED OBSERVATION: THE REQUEST RAN AT LEAST LIMIT_S.
    def record_timeout(self, limit_s: float) -> None:
        limit = max(0.0, float(limit_s))
        with self._lock:
            if limit > self._max_s:
                self._max_s = limit
            if self._samples == 0:
                self._ewma_s = max(self._ewma_s, limit)
                self._samples = 1
            else:
                blended = self._alpha * limit + (1.0 - self._alpha) * self._ewma_s
                self._ewma_s = max(self._ewma_s, blended)


    # RECORDS A SINGLE LATENCY SAMPLE INTO THE EWMA.
    def _record(self, sample: float) -> None:
        if sample <= 0.0:
            return
        with self._lock:
            if self._samples == 0:
                self._ewma_s = sample
            else:
                self._ewma_s = self._alpha * sample + (1.0 - self._alpha) * self._ewma_s
            self._samples += 1
            if sample > self._max_s:
                self._max_s = sample


    # PREDICTS A BOUNDED PER-REQUEST TIMEOUT IN SECONDS.
    def predict_timeout(
        self,
        audio_seconds: float = 0.0,
        *,
        min_s: float = 30.0,
        max_s: float = 180.0,
        safety: float = 2.5,
        per_second: float = 2.0,
        grace_s: float = 15.0,
    ) -> float:
        floor = max(0.0, float(min_s))
        ceiling = max(floor, float(max_s))
        with self._lock:
            if self._samples == 0:
                predicted = floor
            else:
                predicted = (
                    self._ewma_s * float(safety)
                    + max(0.0, float(audio_seconds)) * float(per_second)
                    + float(grace_s)
                )
                predicted = max(predicted, floor)
        return min(ceiling, predicted)


class BackoffPolicy:
    """Thread-safe exponential backoff with jitter and overload amplification.

    ``next_delay(attempt)`` returns the seconds to wait before retry number
    ``attempt`` (1-based). The base delay doubles per attempt up to ``cap_s``;
    an amplification factor grows while failures keep happening (a struggling or
    overloaded backend is given progressively more breathing room) and resets on
    success. Jitter decorrelates concurrent workers so they do not all retry in
    lockstep (thundering herd).

    An optional ``rng`` makes the jitter deterministic for tests.
    """

    # INITIALIZE THE BACKOFF POLICY WITH BASE/CAP AND AMPLIFICATION.
    def __init__(
        self,
        base_s: float = 1.0,
        cap_s: float = 15.0,
        max_amplification: float = 4.0,
        jitter: bool = True,
        rng: Optional[random.Random] = None,
    ):
        self._lock = threading.Lock()
        self.base_s = max(0.0, float(base_s))
        self.cap_s = max(self.base_s, float(cap_s))
        self.max_amplification = max(1.0, float(max_amplification))
        self.jitter = bool(jitter)
        self._rng = rng if rng is not None else random.Random()
        self._consecutive_failures = 0


    # RETURNS THE NUMBER OF CONSECUTIVE FAILURES RECORDED.
    @property
    def consecutive_failures(self) -> int:
        with self._lock:
            return self._consecutive_failures


    # RESETS THE CONSECUTIVE-FAILURE COUNTER.
    def reset(self) -> None:
        with self._lock:
            self._consecutive_failures = 0


    # RECORDS A SUCCESS (RESETS THE FAILURE COUNTER).
    def record_success(self) -> None:
        with self._lock:
            self._consecutive_failures = 0


    # RECORDS A FAILURE (INCREMENT THE FAILURE COUNTER).
    def record_failure(self) -> None:
        with self._lock:
            self._consecutive_failures += 1


    # RETURNS THE OVERLOAD AMPLIFICATION FACTOR (LOCKED).
    def _amplification_locked(self) -> float:
        return min(self.max_amplification, 1.0 + 0.5 * self._consecutive_failures)


    # RETURNS THE SECONDS TO WAIT BEFORE RETRY NUMBER ATTEMPT.
    def next_delay(self, attempt: int) -> float:
        attempt = max(1, int(attempt))
        with self._lock:
            amp = self._amplification_locked()
            exp = min(self.cap_s, self.base_s * (2 ** (attempt - 1)))
            delay = exp * amp
            if self.jitter:
                delay = self._rng.uniform(delay / 2.0, delay)
            return max(0.0, delay)


def suggest_chunk_interval_s(
    rtf_ewma: float,
    rtf_samples: int,
    base_interval_s: float,
    batch_cap_s: float,
    min_samples: int = 3,
) -> Optional[float]:
    """Returns an adapted chunk-interval suggestion, or None to keep the base.

    Shared by the HTTP and WebSocket stream clients so both transports adapt
    to the backend's real-time factor (processing seconds per spoken audio
    second) with identical bands, relative to the configured base interval:

    * RTF <= 0.35  -> 0.4 x base (floored at 2 s) - very fast backend (GPU):
      shorter chunks for more responsive transcripts.
    * RTF <= 0.7   -> 0.6 x base (floored at 2 s) - fast backend.
    * RTF <= 1.3   -> None - the backend keeps up with live speech; keep base.
    * RTF >  1.3   -> 1.6 x base (capped by the batch window) - struggling
      backend: longer chunks mean fewer requests/messages, each amortizing
      the backend's large fixed per-request overhead over more audio.

    Returns None before ``min_samples`` RTF samples exist (nothing learned
    yet), meaning "keep the configured interval".
    """
    if int(rtf_samples) < min_samples:
        return None
    rtf = float(rtf_ewma)
    if rtf <= 0.0:
        return None
    base = max(1.0, float(base_interval_s))
    if rtf <= 0.35:
        return max(2.0, base * 0.4)
    if rtf <= 0.7:
        return max(2.0, base * 0.6)
    if rtf <= 1.3:
        return None
    cap = max(base, float(batch_cap_s))
    return min(base * 1.6, cap)