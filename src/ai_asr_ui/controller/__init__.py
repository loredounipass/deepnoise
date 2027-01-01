"""
AI ASR UI Controller package (DearPyGui bridge).

The controller is split into focused sub-modules kept small and decoupled
while preserving the exact public API (``AsrControllerMixin``) and behavior.
``window.py`` keeps importing ``AsrControllerMixin`` from this package, so
nothing else in the codebase had to change.

* :mod:`controller.service` - service ownership, user intent, polling, lifecycle.
* :mod:`controller.editor` - the wrapped transcript text editor (caret, selection,
  keyboard, mouse, word-wrap & measurements).
* :mod:`controller.view` - DearPyGui render helpers (switch, mic, counters...).
"""

from .service import AsrServiceMixin
from .editor import AsrEditorMixin
from .view import AsrViewMixin


class AsrControllerMixin(AsrServiceMixin, AsrEditorMixin, AsrViewMixin):
    """Bridges the AI ASR logic/transport layers to the DearPyGui UI."""


__all__ = [
    "AsrControllerMixin",
    "AsrServiceMixin",
    "AsrEditorMixin",
    "AsrViewMixin",
]
