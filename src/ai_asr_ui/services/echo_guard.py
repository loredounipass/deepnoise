"""
Conservative acoustic-echo / duplication guard for the mic+system mixer.

Problem
-------
When system audio plays through the **speakers**, the microphone physically
re-records it. The mixer therefore receives the same content twice: once clean
from the WASAPI loopback and once as a slightly delayed, attenuated echo in the
microphone channel. Adding the two makes Whisper hear words doubled / repeated.

Approach
--------
A single-dominant-path echo estimator. For the current microphone block it
searches a short lag range for the delayed loopback reference that best explains
the microphone (least-squares gain + normalized cross-correlation), then
subtracts that echo estimate from the microphone:

    mic_clean = mic - gain * ref_delayed

Because the subtraction only removes the component *correlated* with the
reference, uncorrelated content (the user's actual voice) survives in the
residual. A conservative correlation / energy gate keeps the guard a strict
no-op when the microphone is not dominated by echo (headphones, or voice over
quiet music), so it can never silently swallow speech.

This is deliberately simple (one direct path, re-estimated every block): it
removes the dominant speaker->mic echo that causes the doubling, without the
cost / risk of a full adaptive filter. Pure signal processing: no I/O, no UI.
"""

from __future__ import annotations

import collections
from typing import Optional

import numpy as np

_EPS = 1e-12


class EchoSuppressor:
    """Estimates and subtracts the microphone's echo of the loopback reference.

    Call :meth:`process` once per mixer tick with the microphone block and the
    aligned system/loopback block (both mono, same sample rate). Returns the
    echo-cancelled microphone block (same length). ``echo_ratio`` reports the
    fraction of microphone energy that was identified as echo (diagnostic).
    """

    def __init__(
        self,
        sample_rate: int = 16_000,
        max_lag_s: float = 0.30,
        lag_step_s: float = 0.02,
        correlation_threshold: float = 0.45,
        energy_fraction: float = 0.10,
    ):
        self.rate = max(1, int(sample_rate))
        self.max_lag = max(0, int(round(max_lag_s * self.rate)))
        self.lag_step = max(1, int(round(lag_step_s * self.rate)))
        self.correlation_threshold = float(correlation_threshold)
        self.energy_fraction = float(energy_fraction)
        # Reference history long enough to align the newest block at max lag.
        self._ref_hist: "collections.deque[float]" = collections.deque(maxlen=self.max_lag + 4096)
        self._echo_ratio_ewma = 0.0
        self.last_lag_samples = 0

    def reset(self) -> None:
        self._ref_hist.clear()
        self._echo_ratio_ewma = 0.0
        self.last_lag_samples = 0

    @property
    def echo_ratio(self) -> float:
        """Smoothed fraction (0..1) of mic energy currently identified as echo."""
        return self._echo_ratio_ewma

    def _lags(self, block_len: int):
        """Candidate lags that the reference history can currently align."""
        need = self.max_lag + block_len
        available = len(self._ref_hist)
        lag = 0
        while lag <= self.max_lag and available >= lag + block_len:
            yield lag
            lag += self.lag_step

    def process(self, mic: np.ndarray, ref: np.ndarray) -> np.ndarray:
        """Returns the echo-cancelled ``mic`` block; updates internal state."""
        mic = np.asarray(mic, dtype=np.float32).ravel()
        ref = np.asarray(ref, dtype=np.float32).ravel()
        if mic.size == 0:
            return mic
        n = mic.size
        # Track reference history (sample-aligned with the most recent block).
        if ref.size:
            self._ref_hist.extend(ref.tolist())

        best_r = 0.0
        best_gain = 0.0
        best_lag = 0
        best_ref_aligned: Optional[np.ndarray] = None

        ref_arr = np.fromiter(self._ref_hist, dtype=np.float64, count=len(self._ref_hist))
        mic_c = mic.astype(np.float64)
        mic_energy = float(np.dot(mic_c, mic_c))

        for lag in self._lags(n):
            # Reference samples that were `lag` samples before this block.
            if lag == 0:
                ref_aligned = ref_arr[-n:]
            else:
                ref_aligned = ref_arr[-(lag + n):-lag]
            if ref_aligned.size != n:
                continue
            rc = ref_aligned - ref_aligned.mean()
            rc_energy = float(np.dot(rc, rc))
            if rc_energy <= _EPS:
                continue
            mc = mic_c - mic_c.mean()
            num = float(np.dot(mc, rc))
            r = num / (np.sqrt(max(mic_energy, _EPS)) * np.sqrt(rc_energy) + _EPS)
            if r > best_r:
                best_r = r
                best_gain = num / (rc_energy + _EPS)
                best_lag = lag
                best_ref_aligned = ref_aligned

        # Diagnostic: how much of the mic is explained by the best echo fit.
        explained = 0.0
        if best_ref_aligned is not None and mic_energy > _EPS:
            echo_sig = best_gain * (best_ref_aligned - best_ref_aligned.mean())
            echo_energy = float(np.dot(echo_sig, echo_sig))
            explained = min(1.0, echo_energy / mic_energy)

        self.last_lag_samples = best_lag
        # Smooth the diagnostic for a stable readout.
        self._echo_ratio_ewma = 0.8 * self._echo_ratio_ewma + 0.2 * (
            explained if best_r >= self.correlation_threshold else 0.0
        )

        # Conservative gate: only subtract when the reference clearly explains
        # the microphone (high correlation AND a meaningful energy share).
        if (
            best_ref_aligned is not None
            and best_r >= self.correlation_threshold
            and explained >= self.energy_fraction
        ):
            cleaned = mic_c - best_gain * best_ref_aligned
            return np.clip(cleaned, -1.0, 1.0).astype(np.float32)
        return mic
