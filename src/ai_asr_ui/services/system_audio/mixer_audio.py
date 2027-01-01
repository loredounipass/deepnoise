"""Audio mixing: the deadline-paced mixer loop, tail drain and WAV encoding.

Mixin for :class:`MixedAudioCapture` plus the module-level ``_fit`` and
``_peak_safe_mix`` helpers it composes the mic+system stream with.
"""
from __future__ import annotations

import time
from typing import Optional

import numpy as np

from ..audio_segmenter import StreamingResampler, normalize_audio
from .constants import (
    MIXER_RATE,
    MIXER_TICK_S,
    MIXER_TICK_SAMPLES,
    _BUFFER_TARGET_TICKS,
    _CATCHUP_MAX_TICKS,
    _CATCHUP_THRESHOLD_SAMPLES,
    _LOOPBACK_STALLED_ERROR,
    _PRIME_TIMEOUT_S,
)
from .fifo import _PcmFifo

# PAD/TRIMS AUDIO TO EXACTLY N SAMPLES.
def _fit(audio: np.ndarray, n: int) -> np.ndarray:
    if audio.size == n:
        return audio.astype(np.float32, copy=False)
    if audio.size > n:
        return audio[:n].astype(np.float32, copy=False)
    return np.concatenate([audio, np.zeros(n - audio.size, dtype=np.float32)])


# SUMS MIC + SYSTEM WITHOUT CLIPPING; SCALES DOWN ONLY ON OVERFLOW.
def _peak_safe_mix(mic: np.ndarray, sysb: Optional[np.ndarray]) -> np.ndarray:
    if sysb is not None and sysb.size:
        mixed = mic.astype(np.float32, copy=False) + sysb.astype(np.float32, copy=False)
    else:
        mixed = mic.astype(np.float32, copy=False)
    if mixed.size:
        peak = float(np.max(np.abs(mixed)))
        if peak > 1.0:
            mixed = mixed * np.float32(0.999 / peak)
    return np.clip(mixed, -1.0, 1.0).astype(np.float32, copy=False)


class _AudioMixin:
    """Mixer-loop / audio-processing methods (mixed into MixedAudioCapture)."""

    # ECHO-CANCELS MIC AGAINST THE LOOPBACK (NO-OP IF ABSENT).
    def _apply_echo_guard(self, mic: np.ndarray, sysb: Optional[np.ndarray]) -> np.ndarray:
        guard = self._echo_guard
        if guard is None or sysb is None:
            return mic
        try:
            return guard.process(mic, sysb)
        except Exception:
            return mic


    # TRACKS THE 10TH-PERCENTILE IDLE MICROPHONE RMS (LOOPBACK IGNORED).
    def _update_ambient_locked(self, mic: np.ndarray) -> None:
        if mic is None or mic.size == 0:
            return
        try:
            centered = mic.astype(np.float64)
            centered = centered - centered.mean()
            rms = float(np.sqrt(np.mean(centered * centered)))
        except Exception:
            return
        self._ambient_window.append(rms)
        if len(self._ambient_window) <= 3:
            self._ambient_rms = min(self._ambient_window)
        else:
            self._ambient_rms = float(
                np.percentile(np.fromiter(self._ambient_window, dtype=np.float64), 10)
            )


    # MOVES UP TO TARGET BUFFERED SAMPLES INTO THE RESAMPLER.
    @staticmethod
    def _preload_fifo(fifo: _PcmFifo, resampler: StreamingResampler, block: int, target: int) -> int:
        moved = 0
        while target - moved >= block and fifo.available >= block:
            resampler.push(fifo.read(block))
            moved += block
        tail = min(target - moved, fifo.available)
        if tail > 0:
            resampler.push(fifo.read(tail))
            moved += tail
        return moved


    # RUNS THE DEADLINE-PACED MIXER LOOP, EMITTING 20 MS TICKS.
    def _mixer_loop(self, stop_event: threading.Event):
        with self._lock:
            mic_rate = max(1, int(self._capture_rate))
            lb = self._loopback
        if lb is not None and not lb.is_running:
            lb = None
        n_mic = max(1, int(round(mic_rate * MIXER_TICK_S)))
        mic_rs = StreamingResampler(mic_rate, MIXER_RATE)
        sys_rs: Optional[StreamingResampler] = None
        n_sys = 0
        if lb is not None:
            sys_rate = max(1, int(lb.rate))
            n_sys = max(1, int(round(sys_rate * MIXER_TICK_S)))
            sys_rs = StreamingResampler(sys_rate, MIXER_RATE)

        mic_target = n_mic * _BUFFER_TARGET_TICKS
        sys_target = n_sys * _BUFFER_TARGET_TICKS
        deadline = time.monotonic() + _PRIME_TIMEOUT_S
        while not stop_event.is_set():
            mic_ready = self._mic_fifo.available >= mic_target
            sys_ready = (
                sys_rs is None
                or lb is None
                or not lb.is_running
                or lb.fifo.available >= sys_target
            )
            if mic_ready and sys_ready:
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            if stop_event.wait(min(0.005, remaining)):
                break
        if stop_event.is_set() or self._mixer_stop is not stop_event:
            return
        with self._lock:
            if stop_event.is_set() or self._mixer_stop is not stop_event:
                return
            self._preload_fifo(self._mic_fifo, mic_rs, n_mic, mic_target)
            if sys_rs is not None and lb is not None and lb.is_running:
                self._preload_fifo(lb.fifo, sys_rs, n_sys, sys_target)
            else:
                sys_rs = None
            self._mic_rs = mic_rs
            self._sys_rs = sys_rs
            self._rs_lb = lb if sys_rs is not None else None

        try:
            next_tick = time.monotonic()
            while not stop_event.is_set():
                now = time.monotonic()
                if now < next_tick:
                    if stop_event.wait(next_tick - now):
                        break
                    continue
                next_tick += MIXER_TICK_S
                if next_tick < now - 0.25:
                    next_tick = now + MIXER_TICK_S
                if stop_event.is_set():
                    break

                mixed = None
                level = 0.0
                with self._lock:
                    if stop_event.is_set() or self._mixer_stop is not stop_event:
                        break
                    if (
                        sys_rs is not None
                        and lb is not None
                        and not lb.is_running
                    ):
                        if self._loopback is lb and not self._loopback_error:
                            self._loopback_error = (
                                getattr(lb, "last_error", None)
                                or _LOOPBACK_STALLED_ERROR
                            )
                        sys_rs = None
                        self._sys_rs = None
                        self._rs_lb = None

                    mic_avail = self._mic_fifo.available
                    if mic_avail > 0:
                        mic_rs.push(self._mic_fifo.read(mic_avail))
                    active_lb = (
                        lb
                        if (
                            sys_rs is not None
                            and lb is not None
                            and lb.is_running
                        )
                        else None
                    )
                    if active_lb is not None:
                        sys_avail = active_lb.fifo.available
                        if sys_avail > 0:
                            sys_rs.push(active_lb.fifo.read(sys_avail))

                    mic_outputs = mic_rs.available_outputs()
                    if mic_outputs < MIXER_TICK_SAMPLES:
                        continue

                    ticks_to_emit = 1
                    if mic_outputs > _CATCHUP_THRESHOLD_SAMPLES:
                        ticks_to_emit = min(
                            _CATCHUP_MAX_TICKS,
                            max(
                                1,
                                mic_outputs // MIXER_TICK_SAMPLES
                                - _BUFFER_TARGET_TICKS,
                            ),
                        )
                    for _ in range(ticks_to_emit):
                        if mic_rs.available_outputs() < MIXER_TICK_SAMPLES:
                            break
                        sysb = None
                        if active_lb is not None and sys_rs is not None:
                            if (
                                sys_rs.available_outputs()
                                >= MIXER_TICK_SAMPLES
                            ):
                                sysb = sys_rs.pull(MIXER_TICK_SAMPLES)
                        mic = mic_rs.pull(MIXER_TICK_SAMPLES)
                        mic = self._apply_echo_guard(mic, sysb)
                        mixed = _peak_safe_mix(mic, sysb)
                        level = (
                            float(np.max(np.abs(mixed))) if mixed.size else 0.0
                        )

                        if self._recording:
                            if self._streaming and self._segmenter is not None:
                                try:
                                    self._segmenter.feed(mixed)
                                except Exception:
                                    pass
                            elif not self._streaming:
                                self._frames.append(mixed.copy())
                        else:
                            self._update_ambient_locked(mic)
                        if not self._warm:
                            break
                    if not self._warm:
                        break

                if mixed is not None and self.on_level is not None and mixed.size:
                    try:
                        self.on_level(level)
                    except Exception:
                        pass
        finally:
            with self._lock:
                if self._mic_rs is mic_rs:
                    self._mic_rs = None
                    self._sys_rs = None
                    self._rs_lb = None


    # DELIVERS BUFFERED CAPTURE TO THE ACTIVE RECORDING BEFORE STOP.
    def _drain_tail_locked(self) -> None:
        mic_rs = self._mic_rs
        if mic_rs is None:
            return
        mic_avail = self._mic_fifo.available
        if mic_avail > 0:
            mic_rs.push(self._mic_fifo.read(mic_avail))
        sys_rs = self._sys_rs
        lb = self._rs_lb
        active_lb = lb if (sys_rs is not None and lb is not None and lb.is_running) else None
        if active_lb is not None:
            sys_avail = active_lb.fifo.available
            if sys_avail > 0:
                sys_rs.push(active_lb.fifo.read(sys_avail))
        while mic_rs.available_outputs() >= MIXER_TICK_SAMPLES:
            sysb = None
            if (
                active_lb is not None
                and sys_rs is not None
                and sys_rs.available_outputs() >= MIXER_TICK_SAMPLES
            ):
                sysb = sys_rs.pull(MIXER_TICK_SAMPLES)
            mic = mic_rs.pull(MIXER_TICK_SAMPLES)
            mic = self._apply_echo_guard(mic, sysb)
            mixed = _peak_safe_mix(mic, sysb)
            if self._recording:
                if self._streaming and self._segmenter is not None:
                    try:
                        self._segmenter.feed(mixed)
                    except Exception:
                        pass
                elif not self._streaming:
                    self._frames.append(mixed.copy())


    # CONVERTS FLOAT MONO AUDIO (ALREADY AT 16 KHZ) TO A 16-BIT PCM WAV.
    def _encode_wav(self, audio: np.ndarray) -> bytes:
        import io
        import wave

        audio = normalize_audio(audio)
        pcm = np.clip(audio, -1.0, 1.0)
        pcm = np.rint(pcm * 32767.0).astype(np.int16)
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wf:
            wf.setnchannels(self.channels)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate_hz)
            wf.writeframes(pcm.tobytes())
        return buffer.getvalue()