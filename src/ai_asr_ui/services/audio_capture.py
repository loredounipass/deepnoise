"""
Microphone capture service.

Records mono PCM from the default (or a selected) input device into an
in-memory buffer and encodes it to a 16-bit WAV at Whisper's native 16 kHz.
Pure audio I/O: no networking and no UI. If the device cannot run at 16 kHz,
the capture falls back to the device default rate and resamples in software.
"""

import io
import threading
import time
import wave
from typing import Callable, Optional

import numpy as np
import sounddevice as sd

from ..config import DEFAULT_ASR_CONFIG
from ..domain.models import RecordingChunk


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

    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording

    # --- capture lifecycle -------------------------------------------------

    def start(self):
        """Opens the input stream and begins buffering audio."""
        with self._lock:
            if self._recording:
                return
            self._frames = []
            self._started_at = time.monotonic()
            self._open_stream()
            self._recording = True

    def _open_stream(self):
        """Tries the native 16 kHz rate first, then the device default rate."""
        candidate_rates = [self.sample_rate_hz]
        try:
            dev_info = sd.query_devices(self.device, "input")
            default_rate = int(dev_info.get("default_samplerate") or 0)
            if default_rate and default_rate not in candidate_rates:
                candidate_rates.append(default_rate)
        except Exception:
            pass

        last_err: Optional[Exception] = None
        for rate in candidate_rates:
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
        """PortAudio callback: downmix to mono and buffer a copy."""
        if not self._recording:
            return
        try:
            if indata.ndim > 1 and indata.shape[1] >= 2:
                mono = indata.mean(axis=1)
            elif indata.ndim > 1:
                mono = indata[:, 0]
            else:
                mono = indata
            mono = np.asarray(mono, dtype=np.float32)
            self._frames.append(mono.copy())

            if self.on_level is not None and mono.size:
                try:
                    self.on_level(float(np.max(np.abs(mono))))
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
            self._stream = None
            duration = time.monotonic() - self._started_at

        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

        with self._lock:
            frames = self._frames
            self._frames = []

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
        """Linearly resamples ``audio`` to the target sample rate if needed."""
        src_rate = self._capture_rate
        if src_rate == self.sample_rate_hz or audio.size == 0:
            return audio
        duration = audio.size / float(src_rate)
        n_target = int(round(duration * self.sample_rate_hz))
        if n_target <= 0:
            return audio
        x_src = np.arange(audio.size, dtype=np.float64)
        x_tgt = np.linspace(0, audio.size - 1, n_target, dtype=np.float64)
        return np.interp(x_tgt, x_src, audio).astype(np.float32)

    def _encode_wav(self, audio: np.ndarray) -> bytes:
        """Converts float mono audio to a 16-bit PCM WAV byte string."""
        audio = self._resample(audio)
        pcm = np.clip(audio, -1.0, 1.0)
        pcm = (pcm * 32767.0).astype(np.int16)
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wf:
            wf.setnchannels(self.channels)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate_hz)
            wf.writeframes(pcm.tobytes())
        return buffer.getvalue()