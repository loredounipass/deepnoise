"""Tuning constants for the system-audio (loopback + mic mixer) capture.

Shared by :mod:`fifo`, :mod:`loopback` and :mod:`mixer`. Pure values: no
imports, no side effects.
"""

MIC_PROBE_SECONDS = 0.4
_SILENT_PEAK = 1e-9
_ACCESS_CACHE_SECONDS = 30.0
_PROBE_RATES = None

MIXER_RATE = 16_000
MIXER_TICK_S = 0.02
MIXER_TICK_SAMPLES = 320
_FIFO_MAX = 240_000
_LOOPBACK_BLOCK_SECONDS = 0.01
_BUFFER_TARGET_TICKS = 3
_PRIME_TIMEOUT_S = 0.30
_LOOPBACK_STALLED_ERROR = "system-audio loopback reader stopped"
_CATCHUP_THRESHOLD_SAMPLES = (_BUFFER_TARGET_TICKS + 2) * MIXER_TICK_SAMPLES
_CATCHUP_MAX_TICKS = 8