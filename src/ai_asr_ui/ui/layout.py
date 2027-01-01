"""
AI ASR UI Layout Mixin - aggregate entry point.

Constructs and dynamically relayouts the resizable anodized-silver iPhone-5
liquid-glass dual-pane window UI.

Background gradients use `dpg.add_image` (which never blocks mouse clicks)
inside opaque silver/glass `window`/`child_window` containers, while small
isolated `drawlist` widgets (capsule toggle+mic, ASR Ready pill, dividers)
live in dedicated non-overlapping containers so every button works cleanly.

The layout was split into focused sub-modules to keep each file small and
decoupled while preserving the exact public API (``AIAsrLayoutMixin``) and
behavior. ``window.py`` keeps importing ``AIAsrLayoutMixin`` from this module, so
nothing else in the codebase had to change.

* :mod:`layout_geometry` - pure layout metrics / positions / geometry.
* :mod:`layout_textures` - static icon & gradient texture generation.
* :mod:`layout_build`    - window hierarchy construction (root, title, language,
  footer, history).
* :mod:`layout_panes`    - dual frosted-glass panes + capsule interaction.
* :mod:`layout_relayout` - resize reflow & exact text alignment.
"""

from .layout_geometry import LayoutGeometryMixin
from .layout_textures import LayoutTexturesMixin
from .layout_build import LayoutBuildMixin
from .layout_panes import LayoutPanesMixin
from .layout_relayout import LayoutRelayoutMixin


class AIAsrLayoutMixin(
    LayoutGeometryMixin,
    LayoutTexturesMixin,
    LayoutBuildMixin,
    LayoutPanesMixin,
    LayoutRelayoutMixin,
):
    """Mixin for AI ASR UI texture loading, initial layout, and live resize reflow."""
