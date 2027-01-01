"""Live audio segmentation package (split from the former audio_segmenter module).

Re-exports the same public API the single-module version exposed, so every
existing ``from ...audio_segmenter import ...`` keeps working unchanged.

* :mod:`dsp` - WAV/resample/downmix/normalize primitives + StreamingResampler.
* :mod:`segmenter` - the AudioSegmenter voice-activity chunker.
"""

from .dsp import (
    DEFAULT_RESAMPLE_TAPS,
    StreamingResampler,
    downmix_to_mono,
    normalize_audio,
    pcm16_to_wav,
    resample_audio,
)
from .segmenter import AudioSegmenter

__all__ = [
    "DEFAULT_RESAMPLE_TAPS",
    "StreamingResampler",
    "downmix_to_mono",
    "normalize_audio",
    "pcm16_to_wav",
    "resample_audio",
    "AudioSegmenter",
]
