"""
AI ASR UI Controller (DearPyGui bridge) - aggregate entry point.

The controller was split into focused sub-modules to keep each file small and
decoupled while preserving the exact public API (``AsrControllerMixin``) and
behavior. ``window.py`` keeps importing ``AsrControllerMixin`` from this module,
so nothing else in the codebase had to change.

* :mod:`asr_constants`     - shared palette / status colors, VK codes, logger.
* :mod:`controller_service` - service ownership, user intent, polling, lifecycle.
* :mod:`controller_editor` - the wrapped transcript text editor (caret, selection,
  keyboard, mouse, word-wrap & measurements).
* :mod:`controller_view`   - DearPyGui render helpers (switch, mic, counters...).
"""

from .controller_service import AsrServiceMixin
from .controller_editor import AsrEditorMixin
from .controller_view import AsrViewMixin


class AsrControllerMixin(AsrServiceMixin, AsrEditorMixin, AsrViewMixin):
    """Bridges the AI ASR logic/transport layers to the DearPyGui UI."""
