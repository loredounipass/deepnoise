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

def _fit(audio: np.ndarray, n: int) -> np.ndarray:
    """Pads/trims ``audio`` to exactly ``n`` samples."""
    if audio.size == n:
        return audio.astype(np.float32, copy=False)
    if audio.size > n:
        return audio[:n].astype(np.float32, copy=False)
    return np.concatenate([audio, np.zeros(n - audio.size, dtype=np.float32)])


def _peak_safe_mix(mic: np.ndarray, sysb: Optional[np.ndarray]) -> np.ndarray:
    """Sums mic + system without clipping; scales down only on overflow."""
    if sysb is not None and sysb.size:
        mixed = mic.astype(np.float32, copy=False) + sysb.astype(np.float32, copy=False)
    else:
        mixed = mic.astype(np.float32, copy=False)
    if mixed.size:
        peak = float(np.max(np.abs(mixed)))
        if peak > 1.0:
            # Linear headroom scaling only on overflow (no limiter/waveshaper).
            mixed = mixed * np.float32(0.999 / peak)
    return np.clip(mixed, -1.0, 1.0).astype(np.float32, copy=False)


class _AudioMixin:
    """Mixer-loop / audio-processing methods (mixed into MixedAudioCapture)."""

    def _apply_echo_guard(self, mic: np.ndarray, sysb: Optional[np.ndarray]) -> np.ndarray:
        """Echo-cancels ``mic`` against the loopback ``sysb`` (no-op if absent)."""
        guard = self._echo_guard
        if guard is None or sysb is None:
            return mic
        try:
            return guard.process(mic, sysb)
        except Exception:
            # Never let a guard error interrupt the audio stream.
            return mic

    def _update_ambient_locked(self, mic: np.ndarray) -> None:
        """Tracks the 10th-percentile idle microphone RMS (loopback ignored)."""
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

    @staticmethod
    def _preload_fifo(fifo: _PcmFifo, resampler: StreamingResampler, block: int, target: int) -> int:
        """Moves up to ``target`` buffered samples into ``resampler``."""
        moved = 0
        while target - moved >= block and fifo.available >= block:
            resampler.push(fifo.read(block))
            moved += block
        tail = min(target - moved, fifo.available)
        if tail > 0:
            resampler.push(fifo.read(tail))
            moved += tail
        return moved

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

        # Prime both streams (~60 ms) before starting the tick clock so callback
        # bursts/jitter (PortAudio blocks are ~26 ms here) never starve a tick
        # or make the mixer skip 20 ms of audio. The resamplers keep the
        # continuity across every block, so consecutive ticks join seamlessly.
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
                # Preload whatever loopback has already buffered; an idle
                # output endpoint simply contributes nothing for now. The tick
                # loop mixes it in as soon as blocks start arriving again, so
                # this is NOT treated as an error and never freezes the mixer.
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
                    # Recover from a long suspend/stall without a burst of ticks.
                    next_tick = now + MIXER_TICK_S
                if stop_event.is_set():
                    break

                mixed = None
                level = 0.0
                # Everything below is atomic with stop/start/drain so the
                # segmenter can never be fed after its flush and the resampler
                # tail can be drained without racing the mixer thread.
                with self._lock:
                    if stop_event.is_set() or self._mixer_stop is not stop_event:
                        break
                    # A loopback reader that died mid-session must fall back to
                    # the microphone portably, never freeze the mixer.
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

                    # Drain whatever each callback produced into its continuous
                    # resampler. Pushing every available sample (not fixed
                    # blocks) keeps the cushion stable and minimizes latency.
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

                    # Never fabricate microphone samples: wait for real mic
                    # audio so the 16 kHz time base stays exact.
                    mic_outputs = mic_rs.available_outputs()
                    if mic_outputs < MIXER_TICK_SAMPLES:
                        continue

                    # Best-effort loopback: mix loopback whenever a full tick
                    # is available, otherwise emit the microphone tick alone.
                    # WASAPI loopback stops delivering blocks entirely while
                    # the output endpoint is idle (e.g. after a video/call
                    # ends), and may resume later in the same recording; the
                    # mixer therefore never waits on loopback once ticking.
                    ticks_to_emit = 1
                    if mic_outputs > _CATCHUP_THRESHOLD_SAMPLES:
                        # Drain a startup/jitter backlog (e.g. loopback stayed
                        # idle during priming and the mic cushion grew) in
                        # bounded bursts instead of adding permanent latency.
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

    def _drain_tail_locked(self) -> None:
        """Delivers buffered capture to the active recording before stop.

        Caller holds ``self._lock``. Pushes any samples still waiting in the
        FIFOs into the continuous resamplers and emits complete 20 ms ticks,
        so the ~60 ms jitter cushion is not lost when stopping and mic /
        loopback stay aligned (at most one partial tick remains buffered).
        """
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

    def _encode_wav(self, audio: np.ndarray) -> bytes:
        """Converts float mono audio (already at 16 kHz) to a 16-bit PCM WAV."""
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
