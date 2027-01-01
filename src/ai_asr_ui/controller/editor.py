"""Wrapped transcript text editor (composed mixin).

``AsrEditorMixin`` composes the focused editor sub-mixins so the public
API and behavior are unchanged while each concern lives in its own
small module:

* :mod:`controller.editor_text` - transcript text, wrapping, measurement, reveal.
* :mod:`controller.editor_caret` - caret, selection and their rendering.
* :mod:`controller.editor_input` - keyboard / mouse input handling.
"""


from .editor_caret import _EditorCaretMixin
from .editor_input import _EditorInputMixin
from .editor_text import _EditorTextMixin


class AsrEditorMixin(
    _EditorTextMixin, _EditorCaretMixin, _EditorInputMixin
):
    """The wrapped transcript text editor: caret, selection, editing, and wrapping."""
