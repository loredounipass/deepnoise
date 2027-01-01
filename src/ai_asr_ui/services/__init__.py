"""
AI ASR service layer.

Application services that orchestrate the transport and domain layers:
microphone capture and the transcription state machine. These modules contain
no DearPyGui imports and are driven by the UI controller through an explicit,
thread-safe event queue.
"""

from .audio_capture import CaptureError, MicrophoneCapture
from .audio_segmenter import AudioSegmenter
from .system_audio import MixedAudioCapture, SystemAudioLoopback
from .transcription_service import (
    EVENT_ERROR,
    EVENT_MIC_ENABLED,
    EVENT_STATE,
    EVENT_STREAM_TRANSCRIPT,
    EVENT_TRANSCRIPT,
    TranscriptionService,
)

__all__ = [
    "CaptureError",
    "MicrophoneCapture",
    "AudioSegmenter",
    "MixedAudioCapture",
    "SystemAudioLoopback",
    "EVENT_ERROR",
    "EVENT_MIC_ENABLED",
    "EVENT_STATE",
    "EVENT_STREAM_TRANSCRIPT",
    "EVENT_TRANSCRIPT",
    "TranscriptionService",
]