"""Pure signal-processing primitives for the ASR audio pipeline.

WAV encoding, Kaiser anti-alias resampling, the continuity-preserving
StreamingResampler, phase-aware mono downmix and peak-safe normalization.
No segmentation / VAD logic lives here (see :mod:`segmenter`).
"""

import io
import wave
from typing import Optional

import numpy as np


def pcm16_to_wav(
    pcm_bytes: bytes,
    sample_rate_hz: int = 16000,
    channels: int = 1,
    sample_width_bytes: int = 2,
) -> bytes:
    """Wraps raw little-endian PCM bytes in a standard RIFF/WAVE header."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(int(channels))
        wf.setsampwidth(int(sample_width_bytes))
        wf.setframerate(int(sample_rate_hz))
        wf.writeframes(pcm_bytes)
    return buf.getvalue()


DEFAULT_RESAMPLE_TAPS = 127
_KAISER_BETA = 8.0


def _design_lowpass_kernel(
    src_rate: int,
    dst_rate: int,
    taps: int = DEFAULT_RESAMPLE_TAPS,
    cutoff_ratio: float = 0.5,
    beta: float = _KAISER_BETA,
) -> np.ndarray:
    """Linear-phase Kaiser-windowed sinc anti-alias low-pass kernel.

    ``cutoff_ratio=0.5`` places the cutoff at the destination Nyquist
    frequency. 127 taps / Kaiser beta 8 keep the speech band flat to ~7 kHz
    while suppressing aliasing from 9 kHz downward by >80 dB at 48k -> 16k.
    """
    taps = int(taps)
    if taps < 3:
        taps = 3
    if taps % 2 == 0:
        taps += 1
    cutoff = float(cutoff_ratio) * float(dst_rate) / float(src_rate)
    k = np.arange(taps, dtype=np.float64) - (taps - 1) / 2.0
    kernel = 2.0 * cutoff * np.sinc(2.0 * cutoff * k) * np.kaiser(taps, beta)
    total = float(kernel.sum())
    if total != 0.0:
        kernel /= total
    return kernel


def resample_audio(
    audio: np.ndarray,
    src_rate: int,
    dst_rate: int,
    taps: int = DEFAULT_RESAMPLE_TAPS,
) -> np.ndarray:
    """Resamples mono float audio; low-pass anti-aliases when downsampling."""
    audio = np.asarray(audio, dtype=np.float32)
    if audio.size == 0 or src_rate == dst_rate or src_rate <= 0 or dst_rate <= 0:
        return audio
    n_target = int(round(audio.size * float(dst_rate) / float(src_rate)))
    if n_target <= 0:
        return audio

    work = audio.astype(np.float64)
    if src_rate > dst_rate:
        kernel = _design_lowpass_kernel(src_rate, dst_rate, taps)
        # Edge-pad before filtering: zero padding would attenuate/ring at both
        # ends of every short block (e.g. the 20 ms mixer ticks), creating a
        # periodic boundary artifact; edge padding keeps block joins seamless.
        pad = kernel.size // 2
        padded = np.pad(work, (pad, pad), mode="edge")
        work = np.convolve(padded, kernel, mode="valid")

    # Exact source-time step so both duration and pitch are preserved.
    step = float(src_rate) / float(dst_rate)
    x_tgt = np.arange(n_target, dtype=np.float64) * step
    x_tgt = np.minimum(x_tgt, float(audio.size - 1))
    x_src = np.arange(audio.size, dtype=np.float64)
    return np.interp(x_tgt, x_src, work).astype(np.float32)


class StreamingResampler:
    """Continuity-preserving streaming resampler for block-by-block audio.

    Unlike calling :func:`resample_audio` on each short block independently,
    the FIR delay line, interpolation phase and pending samples are carried
    across calls, so consecutive 20 ms mixer ticks join with no boundary
    transient. ``push()`` accepts source-rate mono samples; ``pull(n)``
    produces exactly ``n`` destination-rate samples (edge-holding only if the
    next input sample has not arrived yet, i.e. a true underrun).

    The FIR group delay is removed on the first push after reset so output
    sample ``k`` is time-aligned with source sample ``k * src / dst`` (no
    cross-stream lag when mic and loopback run at different rates).
    """

    def __init__(
        self,
        src_rate: int,
        dst_rate: int,
        taps: int = DEFAULT_RESAMPLE_TAPS,
    ):
        self.src_rate = max(1, int(src_rate))
        self.dst_rate = max(1, int(dst_rate))
        self._step = float(self.src_rate) / float(self.dst_rate)
        self._taps = int(max(3, taps if taps % 2 else taps + 1))
        self._kernel = (
            _design_lowpass_kernel(self.src_rate, self.dst_rate, self._taps)
            if self.src_rate > self.dst_rate
            else None
        )
        self._buf = np.zeros(0, dtype=np.float32)
        self._base = 0
        self._pos = 0.0
        self._hist: Optional[np.ndarray] = None
        self._hist_ready = False
        self._delay_pending = self._taps // 2 if self._kernel is not None else 0

    def reset(self) -> None:
        self._buf = np.zeros(0, dtype=np.float32)
        self._base = 0
        self._pos = 0.0
        self._hist = None
        self._hist_ready = False
        self._delay_pending = self._taps // 2 if self._kernel is not None else 0

    def push(self, block: np.ndarray) -> None:
        if block is None:
            return
        arr = np.asarray(block, dtype=np.float32).ravel()
        if arr.size == 0:
            return
        if self._kernel is not None:
            src = arr.astype(np.float64)
            if not self._hist_ready:
                # Seed the FIR history with the first sample (edge padding) so
                # the very first output has no fade-in from digital zero.
                self._hist = np.full(
                    self._taps - 1, float(src[0]), dtype=np.float64
                )
                self._hist_ready = True
            padded = np.concatenate((self._hist, src))
            filtered = np.convolve(padded, self._kernel, mode="valid")
            self._hist = padded[-(self._taps - 1):].copy()
            if self._delay_pending > 0:
                drop = min(self._delay_pending, filtered.size)
                if drop:
                    filtered = filtered[drop:]
                self._delay_pending -= drop
            arr = filtered.astype(np.float32)
        if arr.size == 0:
            return
        if self._buf.size:
            self._buf = np.concatenate((self._buf, arr))
        else:
            self._buf = arr.copy()

    def available_outputs(self) -> int:
        """Number of destination samples ``pull()`` can produce without holding.

        Conservative: requires the next source sample for interpolation, so at
        most ``src/dst`` samples are held back until the next push.
        """
        if self._buf.size < 2:
            return 0
        frontier = self._base + self._buf.size - 1
        if self._pos >= frontier:
            return 0
        return int(np.floor((frontier - 1 - self._pos) / self._step)) + 1

    def pull(self, n_samples: int) -> np.ndarray:
        n = int(n_samples)
        if n <= 0:
            return np.zeros(0, dtype=np.float32)
        positions = self._pos + self._step * np.arange(n, dtype=np.float64)
        if self._buf.size:
            rel = np.floor(positions).astype(np.int64) - self._base
            last = self._buf.size - 1
            r0 = np.clip(rel, 0, last)
            r1 = np.clip(rel + 1, 0, last)
            a = self._buf[r0].astype(np.float64)
            b = self._buf[r1].astype(np.float64)
            frac = positions - np.floor(positions)
            out = (a + (b - a) * frac).astype(np.float32)
        else:
            out = np.zeros(n, dtype=np.float32)
        self._pos = float(positions[-1] + self._step)

        # Discard samples strictly behind the next output time, keeping the
        # floor sample as interpolation anchor for fractional positions.
        target_base = int(np.floor(self._pos))
        if target_base > self._base:
            drop = target_base - self._base
            if drop >= self._buf.size:
                self._base = target_base
                self._buf = self._buf[:0]
            else:
                self._buf = self._buf[drop:].copy()
                self._base = target_base
        return out


def downmix_to_mono(data: np.ndarray) -> np.ndarray:
    """Converts mono/multichannel frames to mono without phase cancellation.

    - Silent/dead channels are ignored instead of diluting the active ones.
    - Channels whose waveform is inverted relative to the strongest channel
      (negative correlation < -0.2, e.g. anti-phase stereo mic or loopback)
      are polarity-aligned before averaging, so they add instead of cancel.
    - In-phase channels are averaged, preserving amplitude (L == R -> L).
    """
    arr = np.asarray(data)
    if arr.ndim == 1:
        return arr.astype(np.float32, copy=False)
    if arr.ndim > 2:
        arr = arr.reshape(-1, arr.shape[-1])
    if arr.shape[0] == 0:
        return np.zeros(0, dtype=np.float32)
    if arr.shape[1] == 1:
        return arr[:, 0].astype(np.float32, copy=False)
    x = arr.astype(np.float64)
    rms = np.sqrt(np.mean(x * x, axis=0))
    max_rms = float(rms.max()) if rms.size else 0.0
    if max_rms <= 1e-12:
        return np.zeros(arr.shape[0], dtype=np.float32)
    active = np.where(rms >= max_rms * 1e-3)[0]
    if active.size == 0:
        return np.zeros(arr.shape[0], dtype=np.float32)
    ref_ch = int(active[int(np.argmax(rms[active]))])
    ref_sig = x[:, ref_ch]
    ref_norm = float(np.linalg.norm(ref_sig))
    mixed = np.zeros(arr.shape[0], dtype=np.float64)
    for ch in active:
        sig = x[:, int(ch)]
        if int(ch) != ref_ch and ref_norm > 1e-12:
            sig_norm = float(np.linalg.norm(sig))
            if sig_norm > 1e-12:
                corr = float(np.dot(sig, ref_sig)) / (sig_norm * ref_norm)
                if corr < -0.2:
                    sig = -sig
        mixed += sig
    mixed /= float(active.size)
    return mixed.astype(np.float32)


def normalize_audio(
    audio: np.ndarray,
    target_rms: float = 0.1,
    max_gain: float = 4000.0,
) -> np.ndarray:
    """Boosts quiet audio toward ``target_rms`` with linear, peak-safe gain.

    Quiet audio is amplified toward ``target_rms`` (bounded by ``max_gain`` and
    by peak headroom ``0.98 / peak`` so it can never clip).  Audio already at or
    above the target is never attenuated unless its peak actually exceeds full
    scale, in which case the whole block is scaled linearly to ``0.999`` - this
    avoids hard clipping distortion while preserving the waveform.  No limiter
    or waveshaper is ever applied.
    """
    audio = np.asarray(audio, dtype=np.float32)
    if audio.size == 0:
        return audio
    peak = float(np.max(np.abs(audio)))
    cur_rms = float(np.sqrt(np.mean(np.square(audio, dtype=np.float64))))
    if cur_rms <= 1e-12 and peak <= 0.0:
        return audio

    gain = 1.0
    if target_rms > 0 and cur_rms > 1e-12:
        wanted = float(target_rms) / cur_rms
        if wanted > 1.0:
            gain = min(wanted, float(max_gain))
            if peak > 0.0:
                gain = min(gain, 0.98 / peak)
    # Never exceed full scale: high-level input is scaled down linearly (just
    # enough to avoid int16 wrap/clip), never limited or waveshaped.
    if peak * gain > 0.999:
        gain = 0.999 / peak
    if abs(gain - 1.0) < 1e-12:
        return audio
    return (audio * np.float32(gain)).astype(np.float32)
