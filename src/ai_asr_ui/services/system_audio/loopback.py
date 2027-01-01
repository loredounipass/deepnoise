"""WASAPI loopback capture of the default Windows playback device.

Uses ``pyaudiowpatch`` to record whatever is playing through the output
endpoint (system audio / remote call / video) into a mono FIFO, with
robust device matching against the default output.
"""
from __future__ import annotations

import re
import threading
from typing import Optional

import numpy as np

from ..audio_capture import CaptureError
from ..audio_segmenter import downmix_to_mono
from .constants import _LOOPBACK_BLOCK_SECONDS
from .fifo import _PcmFifo


class SystemAudioLoopback:
    """Captures the default Windows playback device via WASAPI loopback."""

    def __init__(self):
        self.rate = 48_000
        self._channels = 2
        self._pa = None
        self._pa_module = None
        self._stream = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._lock = threading.RLock()
        self.fifo = _PcmFifo()
        self._block_frames = 480
        self.device_name = ""
        self.last_error: Optional[str] = None

    # -- device discovery ---------------------------------------------------

    @staticmethod
    def _normalize_device_name(name: str) -> str:
        """Canonicalizes friendly names for robust default-device matching."""
        text = (name or "").lower()
        text = text.replace("[loopback]", " ")
        text = re.sub(r"[^0-9a-z]+", " ", text)
        return " ".join(text.split())

    @staticmethod
    def _name_match_score(default_norm: str, candidate_norm: str) -> float:
        """Scores how well a loopback endpoint name matches the default output."""
        if not default_norm or not candidate_norm:
            return 0.0
        if candidate_norm == default_norm:
            return 100.0
        if candidate_norm.startswith(default_norm) or default_norm.startswith(
            candidate_norm
        ):
            return 80.0
        d_tokens = set(default_norm.split())
        c_tokens = set(candidate_norm.split())
        if not d_tokens or not c_tokens:
            return 0.0
        common = len(d_tokens & c_tokens)
        if common == 0:
            return 0.0
        # Prioritize long distinctive tokens (e.g. "realtek", "headphones")
        # over generic words such as "audio", "device", "output".
        generic = {"audio", "device", "output", "input", "speakers", "speaker"}
        distinctive = (d_tokens & c_tokens) - generic
        union = len(d_tokens | c_tokens)
        return 10.0 * (common / union) + 5.0 * (len(distinctive) / max(1, len(c_tokens)))

    def _find_loopback(self):
        """Locates the loopback endpoint matching the default WASAPI output."""
        paWASAPI = self._pa_module.paWASAPI
        wasapi = self._pa.get_host_api_info_by_type(paWASAPI)
        default_out = wasapi.get("defaultOutputDevice", -1)
        default_name = ""
        if default_out is not None and default_out >= 0:
            try:
                default_name = self._pa.get_device_info_by_index(default_out)["name"]
            except Exception:
                default_name = ""
        default_norm = self._normalize_device_name(default_name)

        best = None
        best_score = -1.0
        for i in range(self._pa.get_device_count()):
            try:
                info = self._pa.get_device_info_by_index(i)
            except Exception:
                continue
            if not info.get("isLoopbackDevice", False):
                continue
            rate = int(info.get("defaultSampleRate") or 48_000)
            if rate <= 0:
                rate = 48_000
            ch = max(1, int(info.get("maxInputChannels") or 2))
            name = info.get("name", "")
            norm = self._normalize_device_name(name)
            score = self._name_match_score(default_norm, norm)
            if best is None or score > best_score:
                best = (i, rate, ch, name)
                best_score = score
            if score >= 100.0:
                break  # exact match: no need to inspect further devices
        if best is None:
            raise CaptureError(
                "No WASAPI loopback device found - cannot capture system audio."
            )
        return best

    # -- lifecycle ----------------------------------------------------------

    def start(self) -> None:
        with self._lock:
            if self._running and self._stream is not None:
                return
            try:
                import pyaudiowpatch as pyaudio
            except ImportError as err:  # pragma: no cover - dependency guard
                raise CaptureError(
                    "System-audio capture needs the 'pyaudiowpatch' package "
                    "(pip install pyaudiowpatch)."
                ) from err

            self.last_error = None
            self._pa_module = pyaudio
            self._pa = pyaudio.PyAudio()
            try:
                idx, rate, ch, name = self._find_loopback()
                self.rate = rate
                self._channels = ch
                self.device_name = name
                self._block_frames = max(128, int(round(rate * _LOOPBACK_BLOCK_SECONDS)))
                self.fifo.clear()
                self._stream = self._pa.open(
                    format=pyaudio.paFloat32,
                    channels=ch,
                    rate=rate,
                    input=True,
                    input_device_index=idx,
                    frames_per_buffer=self._block_frames,
                )
            except Exception as err:
                self._terminate()
                if isinstance(err, CaptureError):
                    raise
                raise CaptureError(
                    f"Could not open system-audio loopback: {err}"
                ) from err
            self._running = True
            self._thread = threading.Thread(
                target=self._read_loop, name="asr-loopback", daemon=True
            )
            self._thread.start()

    def _read_loop(self) -> None:
        stream = self._stream
        ch = self._channels
        if stream is None:
            self._running = False
            return
        try:
            while self._running:
                try:
                    data = stream.read(
                        self._block_frames, exception_on_overflow=False
                    )
                except Exception as err:
                    if self._running:
                        self.last_error = str(err)
                    break
                arr = np.frombuffer(data, dtype=np.float32)
                if ch > 1 and arr.size >= ch:
                    usable = (arr.size // ch) * ch
                    arr = downmix_to_mono(arr[:usable].reshape(-1, ch))
                else:
                    arr = np.asarray(arr, dtype=np.float32)
                self.fifo.push(np.asarray(arr, dtype=np.float32).copy())
        finally:
            self._running = False

    def stop(self) -> None:
        """Stops the reader, closes the stream and terminates PyAudio safely."""
        # Teardown order matters: closing while the reader thread is blocked in
        # read() can cause a native access violation. stop_stream() unblocks
        # read() -> join -> close -> terminate. Serialized under the lock so
        # concurrent/idempotent stop() calls cannot terminate PyAudio twice or
        # race another caller's stream teardown.
        with self._lock:
            self._running = False
            thread = self._thread
            self._thread = None
            stream = self._stream
            self._stream = None
            if stream is not None:
                try:
                    stream.stop_stream()
                except Exception:
                    pass
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=2.0)
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
            self._terminate()
            self.fifo.clear()

    def _terminate(self) -> None:
        pa = self._pa
        self._pa = None
        if pa is not None:
            try:
                pa.terminate()
            except Exception:
                pass

    @property
    def is_running(self) -> bool:
        return self._running
