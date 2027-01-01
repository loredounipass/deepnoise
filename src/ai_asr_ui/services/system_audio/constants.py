"""Tuning constants for the system-audio (loopback + mic mixer) capture.

Shared by :mod:`fifo`, :mod:`loopback` and :mod:`mixer`. Pure values: no
imports, no side effects.
"""

# Permission-probe tuning (mirrors audio_capture.py).
MIC_PROBE_SECONDS = 0.4
_SILENT_PEAK = 1e-9
_ACCESS_CACHE_SECONDS = 30.0
_PROBE_RATES = None

# Mixer timing: emits exactly one 20 ms block (320 samples @ 16 kHz) per tick.
MIXER_RATE = 16_000
MIXER_TICK_S = 0.02
MIXER_TICK_SAMPLES = 320
# FIFO cap for drift protection: ~5 s at 48 kHz.
_FIFO_MAX = 240_000
# Loopback read block: 10 ms at the endpoint rate (480 frames at 48 kHz),
# giving finer timing granularity than a ~21 ms block.
_LOOPBACK_BLOCK_SECONDS = 0.01
# Prime/hold ~3 mixer ticks (60 ms) per stream so callback jitter (PortAudio
# blocks are ~26 ms here) never starves a tick or makes stale audio accumulate.
_BUFFER_TARGET_TICKS = 3
_PRIME_TIMEOUT_S = 0.30
# WASAPI loopback stops delivering blocks entirely while its output endpoint is
# idle (e.g. after a video/call ends) and may resume later in the same session.
# The mixer therefore never waits on loopback once it is ticking: it emits the
# microphone tick alone and mixes loopback whenever a full tick is available.
# If the microphone cushion grows far beyond the target (e.g. loopback stayed
# idle during priming), a bounded catch-up drains the backlog in a few bursts
# instead of adding permanent live latency.
_LOOPBACK_STALLED_ERROR = "system-audio loopback reader stopped"
_CATCHUP_THRESHOLD_SAMPLES = (_BUFFER_TARGET_TICKS + 2) * MIXER_TICK_SAMPLES
_CATCHUP_MAX_TICKS = 8
