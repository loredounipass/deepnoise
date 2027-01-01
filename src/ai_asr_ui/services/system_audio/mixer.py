"""Microphone + system-audio mixer producing one mono 16 kHz stream.

Composes the device-access, audio and lifecycle mixins. Owns the shared
state (``__init__``) and the read-only diagnostics properties; the heavy
method groups live in :mod:`mixer_devices`, :mod:`mixer_audio` and
:mod:`mixer_lifecycle`.
"""
from __future__ import annotations

import collections
import threading
from typing import Callable, Optional

from ...config import DEFAULT_ASR_CONFIG
from .constants import MIXER_RATE
from ..echo_guard import EchoSuppressor
from .fifo import _PcmFifo
from .loopback import SystemAudioLoopback
from .mixer_audio import _AudioMixin
from .mixer_devices import _DeviceAccessMixin
from .mixer_lifecycle import _LifecycleMixin

class MixedAudioCapture(_DeviceAccessMixin, _AudioMixin, _LifecycleMixin):
    """Microphone + system-audio mixer producing one mono 16 kHz stream."""

    # INITIALIZE THE MIXED CAPTURE WITH SAMPLE RATE, DEVICE AND ECHO GUARD.
    def __init__(
        self,
        sample_rate_hz: int = DEFAULT_ASR_CONFIG.sample_rate_hz,
        channels: int = DEFAULT_ASR_CONFIG.channels,
        device: Optional[int] = None,
        max_seconds: float = DEFAULT_ASR_CONFIG.max_recording_seconds,
        capture_system: bool = True,
        on_level: Optional[Callable[[float], None]] = None,
        echo_suppression: bool = True,
    ):
        self.sample_rate_hz = int(sample_rate_hz)
        self.channels = int(channels)
        self.device = device
        self.max_seconds = float(max_seconds)
        self.capture_system = bool(capture_system)
        self.on_level = on_level

        self._echo_guard = EchoSuppressor(MIXER_RATE) if echo_suppression else None

        self._lock = threading.RLock()
        self._lifecycle_lock = threading.RLock()
        self._stream: Optional[sd.InputStream] = None
        self._loopback: Optional[SystemAudioLoopback] = None
        self._loopback_error: Optional[str] = None
        self._mic_fifo = _PcmFifo()
        self._mixer_thread: Optional[threading.Thread] = None
        self._mixer_stop: Optional[threading.Event] = None
        self._mic_rs: Optional[StreamingResampler] = None
        self._sys_rs: Optional[StreamingResampler] = None
        self._rs_lb: Optional[SystemAudioLoopback] = None
        self._recording = False
        self._streaming = False
        self._segmenter = None
        self._frames: List[np.ndarray] = []
        self._started_at = 0.0
        self._warm = False
        self._capture_rate = self.sample_rate_hz
        self._access_ok_until = 0.0
        self._ambient_window: Deque[float] = collections.deque(maxlen=150)
        self._ambient_rms = 0.0


    # RETURNS TRUE WHILE THE MIXER IS ACTIVELY RECORDING.
    @property
    def is_recording(self) -> bool:
        with self._lock:
            return self._recording


    # RETURNS TRUE WHILE THE MIXER KEEPS THE INPUT STREAM WARM.
    @property
    def is_armed(self) -> bool:
        with self._lock:
            return self._warm and self._mixer_thread is not None and self._mixer_thread.is_alive()


    # RETURNS TRUE WHILE CAPTURE IS IN STREAMING (SEGMENTED) MODE.
    @property
    def is_streaming(self) -> bool:
        with self._lock:
            return self._streaming


    # RETURNS THE MIXER OUTPUT SAMPLE RATE.
    @property
    def capture_rate(self) -> int:
        return MIXER_RATE


    # RETURNS THE IDLE AMBIENT RMS LEVEL LEARNED FROM THE MICROPHONE.
    @property
    def ambient_rms(self) -> float:
        with self._lock:
            return float(self._ambient_rms)


    # SMOOTHED 0..1 FRACTION OF MIC ENERGY CURRENTLY IDENTIFIED AS ECHO.
    @property
    def echo_ratio(self) -> float:
        guard = self._echo_guard
        return float(guard.echo_ratio) if guard is not None else 0.0


    # RETURNS TRUE WHEN THE SYSTEM-AUDIO LOOPBACK IS ACTIVE.
    @property
    def loopback_active(self) -> bool:
        with self._lock:
            lb = self._loopback
            err = self._loopback_error
        return bool(lb is not None and lb.is_running and not err)


    # RETURNS THE NAME OF THE ACTIVE LOOPBACK DEVICE.
    @property
    def loopback_name(self) -> str:
        with self._lock:
            lb = self._loopback
        return getattr(lb, "device_name", "") if lb is not None else ""


    # RETURNS THE LAST LOOPBACK ERROR MESSAGE, IF ANY.
    @property
    def loopback_error(self) -> str:
        with self._lock:
            if self._loopback_error:
                return self._loopback_error
            lb = self._loopback
            if lb is not None and lb.is_running:
                return ""
            return getattr(lb, "last_error", None) or "" if lb is not None else ""


    # RETURNS A HUMAN-READABLE DESCRIPTION OF THE ACTIVE CAPTURE MODE.
    def describe(self) -> str:
        if not self.capture_system:
            return "microphone only (system capture disabled)"
        if self.loopback_active:
            return f"microphone + system audio ({self.loopback_name or 'loopback'})"
        err = self.loopback_error
        return "microphone only" + (f" (loopback unavailable: {err})" if err else "")