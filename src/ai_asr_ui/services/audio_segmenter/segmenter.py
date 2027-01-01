"""Voice-activity chunker for the live streaming transcription pipeline.

Carves a continuous mono stream into strictly-new utterance chunks using an
adaptive noise floor, word-safe heartbeats and pause VAD. The pure signal-
processing primitives live in :mod:`dsp`.
"""

import collections
from typing import Callable, Deque, List, Optional, Tuple

import numpy as np

from .dsp import downmix_to_mono, normalize_audio, resample_audio


class AudioSegmenter:
    """Segments a live float32 mono stream into int16/16 kHz utterance chunks."""

    # INITIALIZE THE SEGMENTER WITH RATES, VAD THRESHOLDS AND CALLBACKS.
    def __init__(
        self,
        capture_rate: int,
        target_rate: int = 16000,
        chunk_interval_s: float = 2.0,
        silence_ms: float = 1000.0,
        min_chunk_seconds: float = 0.1,
        noise_mult: float = 1.5,
        noise_alpha: float = 0.15,
        abs_min_rms: float = 5e-5,
        threshold_ceiling: float = 0.95,
        release_mult: float = 1.15,
        noise_window_s: float = 3.0,
        pre_roll_s: float = 0.15,
        target_rms: float = 0.1,
        max_gain: float = 4000.0,
        stationary_window_s: float = 0.9,
        stationary_cv: float = 0.12,
        initial_noise_floor: float = 0.0,
        da_r: float = 0.995,
        chunk_lookahead_s: float = 0.25,
        trim_silence: bool = True,
        trim_head_s: float = 0.08,
        trim_tail_s: float = 0.12,
        min_speech_seconds: float = 0.06,
        on_chunk: Optional[Callable[[bytes], None]] = None,
    ):
        self.capture_rate = int(capture_rate)
        self.target_rate = int(target_rate)
        self.chunk_interval_s = float(chunk_interval_s)
        self.silence_ms = float(silence_ms)
        self.min_chunk_seconds = float(min_chunk_seconds)
        self.noise_mult = float(noise_mult)
        self.noise_alpha = float(noise_alpha)
        self.abs_min_rms = float(abs_min_rms)
        self.threshold_ceiling = float(threshold_ceiling)
        self.release_mult = float(release_mult)
        self.noise_window_s = float(noise_window_s)
        self.pre_roll_s = float(pre_roll_s)
        self.target_rms = float(target_rms)
        self.max_gain = float(max_gain)
        self.stationary_window_s = float(stationary_window_s)
        self.stationary_cv = float(stationary_cv)
        self._initial_floor = max(0.0, float(initial_noise_floor or 0.0))
        self._da_r = float(da_r)
        self.chunk_lookahead_s = max(0.0, float(chunk_lookahead_s))
        self.trim_silence = bool(trim_silence)
        self.trim_head_s = max(0.0, float(trim_head_s))
        self.trim_tail_s = max(0.0, float(trim_tail_s))
        self.min_speech_seconds = max(0.0, float(min_speech_seconds))
        self.on_chunk = on_chunk

        self._dc_x1 = 0.0
        self._dc_y1 = 0.0
        self._dc_initialized = False

        self._buffer: List[np.ndarray] = []
        self._buffered_samples = 0
        self._elapsed = 0.0
        self._chunk_start_elapsed = 0.0
        self._voice_active = False
        self._chunk_has_voice = False
        self._silence_run_ms = 0.0
        self._noise_window: Deque[Tuple[float, float]] = collections.deque()
        self._noise_floor = 0.0
        self._active_rms: Deque[Tuple[float, float]] = collections.deque()
        self._prev_active_rms: Optional[float] = None
        self._utterance_dynamic = False
        self._utterance_start_elapsed = 0.0
        self._heartbeat_pending = False
        self._heartbeat_deadline = 0.0

        self.chunks_emitted = 0
        self.chunks_discarded = 0
        self.blocks_fed = 0
        self.peak_rms = 0.0

        self._seed_initial_floor()


    # CLEARS ALL BUFFERED STATE (CALL BETWEEN SESSIONS).
    def reset(self) -> None:
        self._reset_buffer(keep_voice=False, now=0.0)
        self._noise_window.clear()
        self._noise_floor = 0.0
        self._elapsed = 0.0
        self._chunk_start_elapsed = 0.0
        self._dc_x1 = 0.0
        self._dc_y1 = 0.0
        self._dc_initialized = False
        self._seed_initial_floor()


    # SEEDS THE NOISE WINDOW WITH AMBIENT LEVEL MEASURED DURING WARM IDLE.
    def _seed_initial_floor(self) -> None:
        floor = self._initial_floor
        if floor <= 0.0:
            return
        self._noise_floor = floor
        for _ in range(20):
            self._noise_window.append((0.0, floor))


    # CONSUMES ONE FLOAT32 MONO BLOCK; FAST AND NEVER RAISES UPWARD.
    def feed(self, block: np.ndarray) -> None:
        if block is None or self.capture_rate <= 0:
            return
        try:
            block = np.asarray(block, dtype=np.float32)
        except Exception:
            return
        if block.size == 0:
            return
        if block.ndim > 1:
            block = downmix_to_mono(block)
        elif block.ndim != 1:
            block = block.ravel()
        if block.size == 0:
            return

        centered = self._remove_dc(block)
        rms = float(np.sqrt(np.mean(np.square(centered, dtype=np.float64))))
        dur = block.size / float(self.capture_rate)
        now = self._elapsed + dur
        self._elapsed = now
        self.blocks_fed += 1
        if rms > self.peak_rms:
            self.peak_rms = rms

        floor = self._current_floor(now)
        onset, release = self._thresholds(floor)

        is_voice = False
        if not self._voice_active:
            if rms >= onset:
                self._voice_active = True
                self._chunk_has_voice = True
                self._silence_run_ms = 0.0
                self._utterance_start_elapsed = now
                self._active_rms.clear()
                self._prev_active_rms = None
                self._utterance_dynamic = False
                is_voice = True
            else:
                self._silence_run_ms = 0.0
        else:
            if rms >= release:
                is_voice = True
                self._chunk_has_voice = True
                self._silence_run_ms = 0.0
            else:
                self._silence_run_ms += dur * 1000.0

        self._buffer.append(centered)
        self._buffered_samples += centered.size
        if not self._chunk_has_voice:
            self._trim_pre_roll()

        self._noise_window.append((now, rms))
        self._trim_noise_window(now)

        if self._voice_active:
            self._track_stationarity(now, rms)
            if not self._voice_active:
                return

        if self._buffered_samples <= 0:
            return
        new_dur = self._buffered_samples / float(self.capture_rate)
        if new_dur < self.min_chunk_seconds:
            return

        pause_close = self._voice_active and self._silence_run_ms >= self.silence_ms
        if pause_close:
            self._flush_chunk(heartbeat=False, now=now)
            return

        interval_end = self._chunk_start_elapsed + self.chunk_interval_s
        if not self._heartbeat_pending and self._chunk_has_voice:
            if now >= interval_end - self.chunk_lookahead_s:
                self._heartbeat_pending = True
                self._heartbeat_deadline = interval_end

        if not self._heartbeat_pending:
            return
        if not self._chunk_has_voice:
            self._heartbeat_pending = False
            self._heartbeat_deadline = 0.0
            return
        if self._is_quiet_cut_block(rms, floor) and len(self._buffer) >= 2:
            carry = self._buffer[-1]
            self._buffer = self._buffer[:-1]
            self._buffered_samples -= int(carry.size)
            self._flush_chunk(heartbeat=True, now=now, carry=carry)
        elif now >= self._heartbeat_deadline:
            self._flush_chunk(heartbeat=True, now=now)


    # EMITS THE BUFFERED TAIL IF IT CONTAINS VOICE, THEN RESETS.
    def flush(self) -> None:
        now = self._elapsed
        if self._chunk_has_voice and self._buffered_samples > 0:
            self._flush_chunk(heartbeat=False, now=now)
        else:
            self._reset_buffer(keep_voice=False, now=now)


    # ONE-POLE DC BLOCKER WITH CONTINUOUS STATE ACROSS BLOCKS.
    def _remove_dc(self, block: np.ndarray) -> np.ndarray:
        x = np.asarray(block, dtype=np.float64)
        if not self._dc_initialized:
            self._dc_x1 = float(x[0]) if x.size else 0.0
            self._dc_y1 = 0.0
            self._dc_initialized = True
        r = self._da_r
        prev_x = self._dc_x1
        prev_y = self._dc_y1
        out = np.empty(x.size, dtype=np.float64)
        for i in range(x.size):
            val = float(x[i])
            y = val - prev_x + r * prev_y
            prev_x = val
            prev_y = y
            out[i] = y
        self._dc_x1 = prev_x
        self._dc_y1 = prev_y
        return out.astype(np.float32)


    # DROPS NOISE-WINDOW ENTRIES OLDER THAN THE WINDOW CUTOFF.
    def _trim_noise_window(self, now: float) -> None:
        cutoff = now - self.noise_window_s
        while self._noise_window and self._noise_window[0][0] < cutoff:
            self._noise_window.popleft()


    # COMPUTES THE NOISE FLOOR FROM THE ROLLING WINDOW (10TH PERCENTILE).
    def _compute_floor_from_window(self) -> float:
        if not self._noise_window:
            return 0.0
        if len(self._noise_window) <= 3:
            floor = min(r for _, r in self._noise_window)
        else:
            vals = np.fromiter(
                (r for _, r in self._noise_window),
                dtype=np.float64,
                count=len(self._noise_window),
            )
            floor = float(np.percentile(vals, 10))
        self._noise_floor = floor
        return floor


    # RETURNS THE CURRENT NOISE FLOOR, TRIMMING THE WINDOW FIRST.
    def _current_floor(self, now: float) -> float:
        self._trim_noise_window(now)
        if not self._noise_window:
            return self._noise_floor
        return self._compute_floor_from_window()


    # RETURNS THE (ONSET, RELEASE) VAD THRESHOLDS FOR A GIVEN FLOOR.
    def _thresholds(self, floor: float) -> Tuple[float, float]:
        onset = floor * self.noise_mult
        release = floor * self.release_mult
        if onset < self.abs_min_rms:
            onset = self.abs_min_rms
        elif onset > self.threshold_ceiling:
            onset = self.threshold_ceiling
        if release < self.abs_min_rms:
            release = self.abs_min_rms
        elif release > self.threshold_ceiling:
            release = self.threshold_ceiling
        return onset, release


    # TRIMS THE BUFFER TO THE PRE-ROLL WINDOW WHEN NOT YET ON VOICE.
    def _trim_pre_roll(self) -> None:
        max_pre = max(1, int(self.pre_roll_s * self.capture_rate))
        while self._buffered_samples > max_pre and len(self._buffer) > 1:
            old = self._buffer.pop(0)
            removed = int(old.size)
            self._buffered_samples -= removed
            self._chunk_start_elapsed += removed / float(self.capture_rate)


    # CLOSES THE GATE ON A LONG, FLAT SIGNAL (STEADY NOISE/TONE).
    def _track_stationarity(self, now: float, rms: float) -> None:
        if (
            self._prev_active_rms is not None
            and self._prev_active_rms > 1e-12
            and len(self._active_rms) >= 2
        ):
            ratio = max(rms, self._prev_active_rms) / max(
                1e-12, min(rms, self._prev_active_rms)
            )
            if ratio > 1.25:
                self._utterance_dynamic = True
        self._prev_active_rms = rms
        self._active_rms.append((now, rms))
        cutoff = now - self.stationary_window_s
        while self._active_rms and self._active_rms[0][0] < cutoff:
            self._active_rms.popleft()

        active_dur = now - self._utterance_start_elapsed
        if active_dur < self.stationary_window_s or len(self._active_rms) < 4:
            return
        vals = np.fromiter(
            (r for _, r in self._active_rms),
            dtype=np.float64,
            count=len(self._active_rms),
        )
        mean = float(vals.mean())
        if mean <= 1e-12:
            return
        cv = float(vals.std()) / mean
        if cv > self.stationary_cv:
            return

        floor = float(np.median(vals))
        had_dynamic = self._utterance_dynamic
        self._noise_floor = floor
        self._noise_window.clear()
        for i in range(20):
            self._noise_window.append((now - i * 0.02, floor))
        self._active_rms.clear()
        if had_dynamic and self._chunk_has_voice and self._buffered_samples > 0:
            self._flush_chunk(heartbeat=False, now=now)
            return
        self.chunks_discarded += 1
        self._reset_buffer(keep_voice=False, now=now)


    # RETURNS TRUE WHEN THIS BLOCK IS A LOW-ENERGY DIP SUITABLE FOR A CUT.
    def _is_quiet_cut_block(self, rms: float, floor: float) -> bool:
        vals = [r for _, r in self._active_rms if r > 0.0]
        if len(vals) >= 3:
            ref = float(np.percentile(np.asarray(vals), 75))
        elif vals:
            ref = max(vals)
        else:
            ref = 0.0
        threshold = max(float(floor) * 1.2, self.abs_min_rms * 0.5, ref * 0.08)
        return rms <= threshold


    # TRIMS LEADING/TRAILING NON-SPEECH AND REJECTS TRANSIENT-ONLY CHUNKS.
    def _trim_chunk_silence(self, audio: np.ndarray) -> np.ndarray:
        if audio.size == 0 or self.capture_rate <= 0:
            return np.zeros(0, dtype=np.float32)
        frame = max(1, int(round(self.capture_rate * 0.01)))
        n_frames = int(np.ceil(audio.size / float(frame)))
        rms = np.empty(n_frames, dtype=np.float64)
        for i in range(n_frames):
            seg = audio[i * frame:(i + 1) * frame]
            rms[i] = float(np.sqrt(np.mean(np.square(seg, dtype=np.float64))))
        peak = float(rms.max()) if rms.size else 0.0
        if peak <= self.abs_min_rms:
            return np.zeros(0, dtype=np.float32)
        floor = float(np.percentile(rms, 5)) if rms.size else 0.0
        threshold = max(floor * 1.5, peak * 0.025)
        active = rms >= threshold
        if not bool(active.any()):
            return np.zeros(0, dtype=np.float32)
        first = int(np.argmax(active))
        last = int(len(active) - 1 - np.argmax(active[::-1]))
        run = 0
        longest = 0
        for flag in active:
            if flag:
                run += 1
                if run > longest:
                    longest = run
            else:
                run = 0
        active_run_seconds = float(longest) * frame / float(self.capture_rate)
        if active_run_seconds < self.min_speech_seconds:
            return np.zeros(0, dtype=np.float32)
        head_pad = int(round(self.trim_head_s * self.capture_rate))
        tail_pad = int(round(self.trim_tail_s * self.capture_rate))
        start = max(0, first * frame - head_pad)
        end = len(audio) if last == n_frames - 1 else (last + 1) * frame
        end = min(len(audio), end + tail_pad)
        if end - start < max(1, int(round(0.05 * self.capture_rate))):
            return np.zeros(0, dtype=np.float32)
        return np.asarray(audio[start:end], dtype=np.float32)


    # EMITS A CHUNK (HEARTBEAT OR PAUSE), OPTIONAL CARRY, THEN RESETS.
    def _flush_chunk(
        self,
        heartbeat: bool,
        now: float,
        carry: Optional[np.ndarray] = None,
    ) -> None:
        if not self._chunk_has_voice or self._buffered_samples == 0:
            self.chunks_discarded += 1
            self._reset_buffer(keep_voice=False, now=now)
            return
        audio = (
            np.concatenate(self._buffer)
            if self._buffer
            else np.zeros(0, dtype=np.float32)
        )
        keep_voice = bool(
            heartbeat and self._voice_active and self._silence_run_ms < self.silence_ms
        )
        self._reset_buffer(keep_voice=keep_voice, now=now)
        if carry is not None and keep_voice:
            carry_arr = np.asarray(carry, dtype=np.float32)
            if carry_arr.size:
                self._buffer = [carry_arr]
                self._buffered_samples = int(carry_arr.size)
                self._chunk_start_elapsed = (
                    now - carry_arr.size / float(self.capture_rate)
                )
        if audio.size == 0:
            return
        if self.trim_silence:
            audio = self._trim_chunk_silence(audio)
            if audio.size == 0:
                self.chunks_discarded += 1
                return
        pcm = self._to_pcm16(audio)
        if not pcm:
            return
        if self.on_chunk is None:
            self.chunks_emitted += 1
            return
        try:
            accepted = self.on_chunk(pcm)
            if accepted is False:
                self.chunks_discarded += 1
            else:
                self.chunks_emitted += 1
        except Exception:
            self.chunks_discarded += 1


    # RESETS THE BUFFER, OPTIONALLY KEEPING VOICE STATE FOR HEARTBEATS.
    def _reset_buffer(self, keep_voice: bool, now: float) -> None:
        self._buffer = []
        self._buffered_samples = 0
        self._chunk_start_elapsed = now
        self._heartbeat_pending = False
        self._heartbeat_deadline = 0.0
        if keep_voice:
            self._chunk_has_voice = False
            return
        self._voice_active = False
        self._chunk_has_voice = False
        self._silence_run_ms = 0.0
        self._active_rms.clear()
        self._prev_active_rms = None
        self._utterance_dynamic = False


    # RESAMPLES, NORMALIZES AND ENCODES AUDIO TO INT16 PCM BYTES.
    def _to_pcm16(self, audio: np.ndarray) -> bytes:
        audio = resample_audio(audio, self.capture_rate, self.target_rate)
        audio = normalize_audio(audio, target_rms=self.target_rms, max_gain=self.max_gain)
        audio = np.clip(audio, -1.0, 1.0)
        pcm = np.rint(audio * 32767.0).astype(np.int16)
        return pcm.tobytes()