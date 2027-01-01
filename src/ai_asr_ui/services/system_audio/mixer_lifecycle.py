"""Capture lifecycle: arm/disarm, start/stop and the warm-mixer rollover.

Mixin for :class:`MixedAudioCapture`. Owns the public capture API and the
streaming/batch start-stop transitions; device and audio work is delegated
to the other mixins through ``self``.
"""
from __future__ import annotations

import threading
import time
from typing import Optional

import numpy as np

from ...domain.models import RecordingChunk
from ..audio_capture import CaptureError
from .constants import MIXER_RATE

class _LifecycleMixin:
    """Lifecycle methods (mixed into MixedAudioCapture)."""

    # OPENS MIC (+ LOOPBACK) AND THE MIXER THREAD IF NOT ALREADY RUNNING.
    def _ensure_started(self):
        with self._lifecycle_lock:
            with self._lock:
                if (
                    self._warm
                    and self._mixer_thread is not None
                    and self._mixer_thread.is_alive()
                ):
                    return
                old_stop = self._mixer_stop
                old_thread = self._mixer_thread
                self._mixer_stop = None
                self._mixer_thread = None
                self._mic_rs = None
                self._sys_rs = None
                self._rs_lb = None
            if old_thread is not None and old_thread.is_alive():
                if old_stop is not None:
                    old_stop.set()
                if old_thread is not threading.current_thread():
                    old_thread.join(timeout=1.0)

            self.check_access()
            start_error = None
            with self._lock:
                if (
                    self._warm
                    and self._mixer_thread is not None
                    and self._mixer_thread.is_alive()
                ):
                    return
                try:
                    if self._stream is None:
                        self._open_mic()
                    if self._loopback is None or not self._loopback.is_running:
                        if self._loopback is not None:
                            try:
                                self._loopback.stop()
                            except Exception:
                                pass
                            self._loopback = None
                        self._open_loopback()
                    self._mic_fifo.clear()
                    if self._loopback is not None:
                        self._loopback.fifo.clear()
                    self._ambient_window.clear()
                    self._ambient_rms = 0.0
                    stop_event = threading.Event()
                    thread = threading.Thread(
                        target=self._mixer_loop,
                        args=(stop_event,),
                        name="asr-mixer",
                        daemon=True,
                    )
                    self._mixer_stop = stop_event
                    self._mixer_thread = thread
                    self._warm = True
                    thread.start()
                except Exception as err:
                    self._warm = False
                    self._mixer_thread = None
                    self._mixer_stop = None
                    start_error = err
            if start_error is not None:
                self._close_streams()
                raise start_error


    # STOPS THE MIXER THREAD AND CLEARS BUFFERED STATE.
    def _stop_mixer(self):
        with self._lock:
            self._warm = False
            self._recording = False
            self._streaming = False
            self._segmenter = None
            self._frames = []
            self._mic_rs = None
            self._sys_rs = None
            self._rs_lb = None
            stop_event = self._mixer_stop
            thread = self._mixer_thread
            self._mixer_stop = None
            self._mixer_thread = None
        if stop_event is not None:
            stop_event.set()
        if thread is not None and thread is not threading.current_thread():
            if thread.is_alive():
                thread.join(timeout=1.5)
        self._mic_fifo.clear()


    # ARMS THE CAPTURE (OPENS MIC + LOOPBACK + MIXER THREAD).
    def arm(self):
        with self._lifecycle_lock:
            self._ensure_started()


    # DISARMS THE CAPTURE (STOPS MIXER AND CLOSES STREAMS).
    def disarm(self):
        with self._lifecycle_lock:
            self._stop_mixer()
            self._close_streams()


    # BEGINS BUFFERING AUDIO, REUSING THE WARM STREAM WHEN ARMED.
    def start(self):
        with self._lifecycle_lock:
            self._ensure_started()
            with self._lock:
                if self._recording:
                    return
                self._frames = []
                self._started_at = time.monotonic()
                self._recording = True
                self._streaming = False
                self._segmenter = None


    # STARTS STREAMING CAPTURE, REUSING THE WARM STREAM WHEN ARMED.
    def start_streaming(self, segmenter):
        with self._lifecycle_lock:
            self._ensure_started()
            with self._lock:
                if self._recording:
                    return
                self._frames = []
                self._started_at = time.monotonic()
                self._segmenter = segmenter
                if segmenter is not None:
                    segmenter.capture_rate = MIXER_RATE
                    segmenter.reset()
                self._streaming = True
                self._recording = True


    # STOPS CAPTURE AND RETURNS THE RECORDED AUDIO AS A WAV CHUNK.
    def stop(self) -> RecordingChunk:
        with self._lifecycle_lock:
            with self._lock:
                if not self._recording:
                    raise CaptureError("Capture is not currently recording.")
                self._drain_tail_locked()
                self._recording = False
                duration = time.monotonic() - self._started_at
                keep_open = self._warm
                frames = self._frames
                self._frames = []
                self._segmenter = None
                self._streaming = False
            if not keep_open:
                self._close_streams()
            if not frames:
                return RecordingChunk(
                    data=b"", sample_rate_hz=self.sample_rate_hz, duration_seconds=0.0
                )
            audio = np.concatenate(frames)
            return RecordingChunk(
                data=self._encode_wav(audio),
                sample_rate_hz=self.sample_rate_hz,
                duration_seconds=duration,
            )


    # STOPS STREAMING CAPTURE, FLUSHING THE SEGMENTER'S BUFFERED TAIL.
    def stop_streaming(self) -> int:
        with self._lifecycle_lock:
            with self._lock:
                if not self._recording:
                    raise CaptureError("Capture is not currently recording.")
                self._drain_tail_locked()
                self._recording = False
                seg = self._segmenter
                self._segmenter = None
                self._streaming = False
                keep_open = self._warm
            if not keep_open:
                self._close_streams()
            emitted = 0
            if seg is not None:
                try:
                    seg.flush()
                    emitted = int(getattr(seg, "chunks_emitted", 0) or 0)
                except Exception:
                    pass
            return emitted


    # DISCARDS ANY BUFFERED AUDIO AND CLOSES ALL STREAMS (ABORT).
    def cancel(self):
        with self._lifecycle_lock:
            self._stop_mixer()
            self._close_streams()


    # ALIAS FOR CANCEL FOR SYMMETRY WITH OTHER RESOURCES.
    def close(self):
        self.cancel()