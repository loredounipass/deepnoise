"""Microphone / loopback device access, permission probing and teardown.

Mixin for :class:`MixedAudioCapture`: probes and opens the input devices
and the WASAPI loopback, and closes them. Shared state lives on the
composed class (its ``__init__``); these methods only operate on ``self``.
"""
from __future__ import annotations

import time
from typing import List, Optional

import numpy as np
import sounddevice as sd

from ..audio_capture import CaptureError
from ..audio_segmenter import downmix_to_mono
from .constants import MIC_PROBE_SECONDS, _ACCESS_CACHE_SECONDS, _SILENT_PEAK
from .loopback import SystemAudioLoopback

class _DeviceAccessMixin:
    """Device open / probe / close methods (mixed into MixedAudioCapture)."""

    # RETURNS CANDIDATE SAMPLE RATES, PREFERRING THE DEVICE NATIVE RATE.
    def _candidate_rates(self) -> List[int]:
        rates: List[int] = []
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


    # OPENS THE MICROPHONE INPUT STREAM AT THE BEST AVAILABLE RATE.
    def _open_mic(self):
        last_err: Optional[Exception] = None
        for rate in self._candidate_rates():
            try:
                self._capture_rate = rate
                self._stream = sd.InputStream(
                    samplerate=rate,
                    channels=self.channels,
                    dtype="float32",
                    device=self.device,
                    callback=self._mic_callback,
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


    # MICROPHONE CALLBACK: DOWNSMIXES TO MONO AND PUSHES TO THE FIFO.
    def _mic_callback(self, indata, frames, time_info, status):
        try:
            mono = downmix_to_mono(indata)
            if mono.size:
                self._mic_fifo.push(np.asarray(mono, dtype=np.float32).copy())
        except Exception:
            pass


    # STARTS SYSTEM-AUDIO CAPTURE; STORES ERROR AND RETURNS FALSE ON FAILURE.
    def _open_loopback(self):
        if not self.capture_system:
            self._loopback_error = ""
            return False
        lb = SystemAudioLoopback()
        try:
            lb.start()
            self._loopback = lb
            self._loopback_error = ""
            return True
        except Exception as err:
            self._loopback = None
            self._loopback_error = str(err)
            try:
                lb.stop()
            except Exception:
                pass
            return False


    # CLOSES THE MICROPHONE STREAM AND THE LOOPBACK CAPTURE.
    def _close_streams(self):
        with self._lock:
            stream, self._stream = self._stream, None
            lb, self._loopback = self._loopback, None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass
        if lb is not None:
            try:
                lb.stop()
            except Exception:
                pass