"""
Microphone capture service.

Records mono PCM from the default (or a selected) input device into an
in-memory buffer and encodes it to a 16-bit WAV at Whisper's native 16 kHz.
Pure audio I/O: no networking and no UI. Capture prefers the device's native
rate (usually 48 or 44.1 kHz) for full-band audio and resamples in software
with an anti-alias FIR, falling back to 16 kHz if the device rejects it.
"""

import collections
import io
import threading
import time
import wave
from typing import Callable, Deque, Optional

import numpy as np
import sounddevice as sd

from ..config import DEFAULT_ASR_CONFIG
from ..domain.models import RecordingChunk
from .audio_segmenter import downmix_to_mono, normalize_audio, resample_audio

# Duration of the pre-recording permission probe and the peak level below
# which a signal is considered "no microphone at all" (a blocked mic delivers
# exact zeros, while a real - even silent - room always carries dither noise).
MIC_PROBE_SECONDS = 0.4
_SILENT_PEAK = 1e-9
# A successful probe is cached this long so repeated recordings do not pay
# the probe delay every time.
_ACCESS_CACHE_SECONDS = 30.0


class CaptureError(Exception):
    """Raised when the microphone cannot be opened or read."""


class MicrophoneCapture:
    """Thread-safe single-shot microphone recorder producing WAV bytes."""

    def __init__(
        self,
        sample_rate_hz: int = DEFAULT_ASR_CONFIG.sample_rate_hz,
        channels: int = DEFAULT_ASR_CONFIG.channels,
        device: Optional[int] = None,
        max_seconds: float = DEFAULT_ASR_CONFIG.max_recording_seconds,
        on_level: Optional[Callable[[float], None]] = None,
    ):
        self.sample_rate_hz = int(sample_rate_hz)
        self.channels = int(channels)
        self.device = device
        self.max_seconds = float(max_seconds)
        self.on_level = on_level  # optional peak-level callback (0.0..1.0)

        self._lock = threading.RLock()
        self._stream: Optional[sd.InputStream] = None
        self._frames = []
        self._recording = False
        self._started_at = 0.0
        self._capture_rate = self.sample_rate_hz
        # Streaming mode: when active, blocks are handed to a segmenter (which
        # emits utterance-sized PCM chunks) instead of being buffered in RAM.
        self._streaming = False
        self._segmenter = None
        # Monotonic deadline until which a successful permission probe is trusted.
        self._access_ok_until = 0.0
        # Warm mode: the input stream stays open between recordings (armed by
        # the microphone toggle) so pressing record starts instantly.
        self._warm = False
        # Idle ambient RMS (10th percentile of recent centered blocks) used to
        # bootstrap the streaming voice gate's noise floor.
        self._ambient_window: Deque[float] = collections.deque(maxlen=150)
        self._ambient_rms = 0.0

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    @property
    def is_armed(self) -> bool:
        """True while the microphone toggle keeps the input stream open."""
        with self._lock:
            return self._warm and self._stream is not None

    @property
    def capture_rate(self) -> int:
        """The sample rate the input stream actually opened at."""
        with self._lock:
            return self._capture_rate

    @property
    def is_streaming(self) -> bool:
        with self._lock:
            return self._streaming

    @property
    def ambient_rms(self) -> float:
        with self._lock:
            return float(self._ambient_rms)

    def _update_ambient_locked(self, mono: np.ndarray) -> None:
        if mono.size == 0:
            return
        try:
            centered = mono.astype(np.float64)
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

    # --- capture lifecycle -------------------------------------------------

    def check_access(self):
        """Verifies microphone access before recording starts.

        Windows delivers all-zero audio to desktop apps when microphone
        privacy access is blocked, instead of raising an error; that silence
        previously surfaced only as "Whisper did not detect speech". A short
        probe distinguishes a blocked/absent microphone up front and raises an
        actionable :class:`CaptureError`. Successful probes are cached briefly
        so repeated recordings do not pay the probe delay every time.
        """
        now = time.monotonic()
        if now < self._access_ok_until:
            return
        peak = self._probe_microphone()
        if peak < _SILENT_PEAK:
            raise CaptureError(
                "No audio signal from the microphone - access may be blocked. "
                "On Windows open Settings > Privacy & security > Microphone and "
                "enable 'Microphone access' and 'Let desktop apps access your "
                "microphone', then check that a working input device is selected."
            )
        self._access_ok_until = now + _ACCESS_CACHE_SECONDS

    def _candidate_rates(self):
        """Prefers the device's native rate for full-band capture, then 16 kHz.

        Capturing at the native 48/44.1 kHz rate and anti-alias resampling in
        software preserves the full speech band and avoids PortAudio/driver
        downsampling to 16 kHz. 16 kHz remains as a fallback for devices that
        cannot open at their nominal default rate.
        """
        rates = []
        try:
            dev_info = sd.query_devices(self.device, "input")
            default_rate = int(dev_info.get("default_samplerate") or 0)
            if default_rate > 0:
                rates.append(default_rate)
        except Exception:
            pass
        if self.sample_rate_hz not in rates:
            rates.append(self.sample_rate_hz)
        return rates

    def _probe_microphone(self) -> float:
        """Opens the input stream briefly and returns the peak sample level."""
        peak = 0.0

        def _on_block(indata, frames, time_info, status):
            nonlocal peak
            try:
                level = float(np.max(np.abs(indata)))
                if level > peak:
                    peak = level
            except Exception:
                pass

        last_err: Optional[Exception] = None
        for rate in self._candidate_rates():
            peak = 0.0
            try:
                with sd.InputStream(
                    samplerate=rate,
                    channels=self.channels,
                    dtype="float32",
                    device=self.device,
                    blocksize=max(1, int(rate * 0.1)),
                    callback=_on_block,
                ):
                    time.sleep(MIC_PROBE_SECONDS)
                return peak
            except Exception as err:
                last_err = err
        raise CaptureError(f"Could not open the microphone: {last_err}") from last_err

    def arm(self):
        """Opens the input stream and keeps it warm until :meth:`disarm`.

        Serialized under ``self._lock`` so concurrent arm calls cannot open two
        devices (leaking one). An already-open stream is simply re-armed
        without another 0.4 s permission probe.
        """
        with self._lock:
            if self._stream is None:
                self.check_access()
                self._open_stream()
                self._ambient_window.clear()
                self._ambient_rms = 0.0
            self._warm = True

    def disarm(self):
        """Closes the warm input stream and discards any in-flight capture."""
        with self._lock:
            self._warm = False
            self._recording = False
            self._streaming = False
            self._segmenter = None
            self._frames = []
            stream = self._stream
            self._stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    def start(self):
        """Begins buffering audio, reusing the warm stream when armed."""
        with self._lock:
            if self._recording:
                return
            if self._stream is None:
                # Cold start: probe permissions, then open the device.
                self.check_access()
                self._open_stream()
            self._frames = []
            self._started_at = time.monotonic()
            self._recording = True

    def start_streaming(self, segmenter):
        """Starts streaming capture, reusing the warm stream when armed.

        Instead of buffering every block in RAM, each captured block is handed to
        ``segmenter`` (an :class:`AudioSegmenter`), which emits utterance-sized
        PCM chunks. This bounds memory regardless of recording length. The
        segmenter's capture rate is synchronized with the rate the stream opened
        at (which may differ from the native 16 kHz request).
        """
        with self._lock:
            if self._recording:
                return
            if self._stream is None:
                # Cold start: probe permissions, then open the device.
                self.check_access()
                self._open_stream()
            self._frames = []
            self._started_at = time.monotonic()
            self._segmenter = segmenter
            if segmenter is not None:
                segmenter.capture_rate = self._capture_rate
                segmenter.reset()
            self._streaming = True
            self._recording = True

    def stop_streaming(self):
        """Stops streaming capture, flushing the segmenter's buffered tail.

        Returns the number of chunks the segmenter emitted (diagnostics). The
        caller is responsible for sending the protocol ``stop`` afterwards.
        """
        with self._lock:
            if not self._recording:
                raise CaptureError("Capture is not currently recording.")
            self._recording = False
            stream = self._stream
            # Keep the device open while armed so the next recording is instant;
            # the callback drops blocks until _recording flips back on.
            keep_open = self._warm and stream is not None
            if not keep_open:
                self._stream = None
            segmenter = self._segmenter
            self._segmenter = None
            self._streaming = False

        if stream is not None and not keep_open:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

        emitted = 0
        if segmenter is not None:
            try:
                segmenter.flush()
                emitted = int(getattr(segmenter, "chunks_emitted", 0) or 0)
            except Exception:
                pass
        return emitted

    def _open_stream(self):
        """Tries the device native rate first, then 16 kHz as a fallback."""
        last_err: Optional[Exception] = None
        for rate in self._candidate_rates():
            try:
                self._capture_rate = rate
                self._stream = sd.InputStream(
                    samplerate=rate,
                    channels=self.channels,
                    dtype="float32",
                    device=self.device,
                    callback=self._callback,
                )
                self._stream.start()
                return
            except Exception as err:  # pragma: no cover - device dependent
                last_err = err
                if self._stream is not None:
                    try:
                        self._stream.close()
                    except Exception:
                        pass
                self._stream = None
        raise CaptureError(f"Could not open the microphone: {last_err}")

    def _callback(self, indata, frames, time_info, status):
        """PortAudio callback: downmix, then buffer or segment under the lock."""
        level = 0.0
        try:
            mono = downmix_to_mono(indata)
            if mono.size:
                level = float(np.max(np.abs(mono)))

            with self._lock:
                if not self._recording:
                    # Warm idle: learn the ambient floor for the next session.
                    self._update_ambient_locked(mono)
                    return
                # Feed/flush are serialized by self._lock so stop_streaming()
                # can never flush the segmenter while a block is being fed.
                if self._streaming:
                    if self._segmenter is not None:
                        self._segmenter.feed(mono)
                else:
                    self._frames.append(mono.copy())

            if self.on_level is not None and mono.size:
                try:
                    self.on_level(level)
                except Exception:
                    pass
        except Exception:
            # Never let a callback error abort the PortAudio stream.
            pass

    def stop(self) -> RecordingChunk:
        """Stops capture and returns the recorded audio as a WAV chunk."""
        with self._lock:
            if not self._recording:
                raise CaptureError("Capture is not currently recording.")
            self._recording = False
            stream = self._stream
            # Keep the device open while armed so the next recording is instant;
            # the callback drops blocks until _recording flips back on.
            keep_open = self._warm and stream is not None
            if not keep_open:
                self._stream = None
            duration = time.monotonic() - self._started_at
            # Detach frames atomically with stopping so a concurrent disarm/
            # cancel cannot clear them between capture stop and encoding.
            frames = self._frames
            self._frames = []

        if stream is not None and not keep_open:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

        if not frames:
            return RecordingChunk(data=b"", sample_rate_hz=self.sample_rate_hz, duration_seconds=0.0)

        audio = np.concatenate(frames)
        wav_bytes = self._encode_wav(audio)
        return RecordingChunk(
            data=wav_bytes,
            sample_rate_hz=self.sample_rate_hz,
            duration_seconds=duration,
        )

    def cancel(self):
        """Discards any buffered audio and closes the stream (abort)."""
        with self._lock:
            self._recording = False
            self._frames = []
            self._streaming = False
            self._segmenter = None
            self._warm = False
            stream = self._stream
            self._stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    def close(self):
        """Alias for :meth:`cancel` for symmetry with other resources."""
        self.cancel()

    # --- encoding ----------------------------------------------------------

    def _resample(self, audio: np.ndarray) -> np.ndarray:
        """Resamples ``audio`` to the target rate (anti-aliased downsampling)."""
        return resample_audio(audio, self._capture_rate, self.sample_rate_hz)

    def _encode_wav(self, audio: np.ndarray) -> bytes:
        """Converts float mono audio to a 16-bit PCM WAV byte string."""
        audio = self._resample(audio)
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