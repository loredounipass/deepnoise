"""System-audio capture package (split from the former system_audio module).

Re-exports the same public API the single-module version exposed, so every
existing ``from ...system_audio import ...`` keeps working unchanged.

* :mod:`constants` - shared tuning values.
* :mod:`fifo` - the thread-safe :class:`_PcmFifo` buffer.
* :mod:`loopback` - :class:`SystemAudioLoopback` (WASAPI loopback capture).
* :mod:`mixer` - :class:`MixedAudioCapture` plus the ``_fit`` /
  ``_peak_safe_mix`` helpers.
"""

from .fifo import _PcmFifo
from .loopback import SystemAudioLoopback
from .mixer import MixedAudioCapture
from .mixer_audio import _fit, _peak_safe_mix

__all__ = [
    "MixedAudioCapture",
    "SystemAudioLoopback",
    "_PcmFifo",
    "_fit",
    "_peak_safe_mix",
]
