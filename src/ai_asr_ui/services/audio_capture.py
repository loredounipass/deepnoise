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

MIC_PROBE_SECONDS = 0.4
_SILENT_PEAK = 1e-9
_ACCESS_CACHE_SECONDS = 30.0


class CaptureError(Exception):
    """Raised when the microphone cannot be opened or read."""


class MicrophoneCapture:
    """Thread-safe single-shot microphone recorder producing WAV bytes."""

    # INITIALIZE THE CAPTURE WITH SAMPLE RATE, CHANNELS, DEVICE AND CALLBACKS.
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
        self.on_level = on_level

        self._lock = threading.RLock()
        self._stream: Optional[sd.InputStream] = None
        self._frames = []
        self._recording = False
        self._started_at = 0.0
        self._capture_rate = self.sample_rate_hz
        self._streaming = False
        self._segmenter = None
        self._access_ok_until = 0.0
        self._warm = False
        self._ambient_window: Deque[float] = collections.deque(maxlen=150)
        self._ambient_rms = 0.0


    # RETURNS TRUE WHILE THE MICROPHONE IS ACTIVELY RECORDING.
    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording


    # RETURNS TRUE WHILE THE MICROPHONE TOGGLE KEEPS THE INPUT STREAM OPEN.
    @property
    def is_armed(self) -> bool:
        with self._lock:
            return self._warm and self._stream is not None


    # RETURNS THE SAMPLE RATE THE INPUT STREAM ACTUALLY OPENED AT.
    @property
    def capture_rate(self) -> int:
        with self._lock:
            return self._capture_rate


    # RETURNS TRUE WHILE CAPTURE IS IN STREAMING (SEGMENTED) MODE.
    @property
    def is_streaming(self) -> bool:
        with self._lock:
            return self._streaming


    # RETURNS THE IDLE AMBIENT RMS LEVEL LEARNED FROM RECENT BLOCKS.
    @property
    def ambient_rms(self) -> float:
        with self._lock:
            return float(self._ambient_rms)


    # UPDATES THE IDLE AMBIENT RMS FROM A CENTERED MONO BLOCK.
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


    # VERIFIES MICROPHONE ACCESS BEFORE RECORDING STARTS.
    def check_access(self):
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


    # RETURNS CANDIDATE SAMPLE RATES, PREFERRING THE DEVICE NATIVE RATE.
    def _candidate_rates(self):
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


    # OPENS THE INPUT STREAM BRIEFLY AND RETURNS THE PEAK SAMPLE LEVEL.
    def _probe_microphone(self) -> float:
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


    # OPENS THE INPUT STREAM AND KEEPS IT WARM UNTIL DISARM.
    def arm(self):
        with self._lock:
            if self._stream is None:
                self.check_access()
                self._open_stream()
                self._ambient_window.clear()
                self._ambient_rms = 0.0
            self._warm = True


    # CLOSES THE WARM INPUT STREAM AND DISCARDS ANY IN-FLIGHT CAPTURE.
    def disarm(self):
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


    # BEGINS BUFFERING AUDIO, REUSING THE WARM STREAM WHEN ARMED.
    def start(self):
        with self._lock:
            if self._recording:
                return
            if self._stream is None:
                self.check_access()
                self._open_stream()
            self._frames = []
            self._started_at = time.monotonic()
            self._recording = True


    # STARTS STREAMING CAPTURE, REUSING THE WARM STREAM WHEN ARMED.
    def start_streaming(self, segmenter):
        with self._lock:
            if self._recording:
                return
            if self._stream is None:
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


    # STOPS STREAMING CAPTURE, FLUSHING THE SEGMENTER'S BUFFERED TAIL.
    def stop_streaming(self):
        with self._lock:
            if not self._recording:
                raise CaptureError("Capture is not currently recording.")
            self._recording = False
            stream = self._stream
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


    # TRIES THE DEVICE NATIVE RATE FIRST, THEN 16 KHZ AS A FALLBACK.
    def _open_stream(self):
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
            except Exception as err:
                last_err = err
                if self._stream is not None:
                    try:
                        self._stream.close()
                    except Exception:
                        pass
                self._stream = None
        raise CaptureError(f"Could not open the microphone: {last_err}")


    # PORTAUDIO CALLBACK: DOWNMIX, THEN BUFFER OR SEGMENT UNDER THE LOCK.
    def _callback(self, indata, frames, time_info, status):
        level = 0.0
        try:
            mono = downmix_to_mono(indata)
            if mono.size:
                level = float(np.max(np.abs(mono)))

            with self._lock:
                if not self._recording:
                    self._update_ambient_locked(mono)
                    return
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
            pass


    # STOPS CAPTURE AND RETURNS THE RECORDED AUDIO AS A WAV CHUNK.
    def stop(self) -> RecordingChunk:
        with self._lock:
            if not self._recording:
                raise CaptureError("Capture is not currently recording.")
            self._recording = False
            stream = self._stream
            keep_open = self._warm and stream is not None
            if not keep_open:
                self._stream = None
            duration = time.monotonic() - self._started_at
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


    # DISCARDS ANY BUFFERED AUDIO AND CLOSES THE STREAM (ABORT).
    def cancel(self):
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


    # ALIAS FOR CANCEL FOR SYMMETRY WITH OTHER RESOURCES.
    def close(self):
        self.cancel()


    # RESAMPLES AUDIO TO THE TARGET RATE (ANTI-ALIASED DOWNSAMPLING).
    def _resample(self, audio: np.ndarray) -> np.ndarray:
        return resample_audio(audio, self._capture_rate, self.sample_rate_hz)


    # CONVERTS FLOAT MONO AUDIO TO A 16-BIT PCM WAV BYTE STRING.
    def _encode_wav(self, audio: np.ndarray) -> bytes:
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