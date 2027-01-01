"""Keyboard / mouse input handling for the transcript editor.

Mixin for :class:`AsrEditorMixin`: typed characters, editing keys,
the queued input drain, and mouse caret placement / dragging.
"""


import time

import dearpygui.dearpygui as dpg

from ..asr_constants import (
    _VK_BACK,
    _VK_DELETE,
    _VK_DOWN,
    _VK_END,
    _VK_HOME,
    _VK_LEFT,
    _VK_RETURN,
    _VK_RIGHT,
    _VK_UP,
)
from ..textutils.text_wrap import (
    raw_to_wrapped_index,
    wrapped_index_to_line_col,
    wrapped_line_bounds,
    x_to_column,
)


class _EditorInputMixin:
    """Keyboard / mouse input methods (mixed into AsrEditorMixin)."""

    # PROCESSES A TYPED CHARACTER INSIDE THE WRAPPED TRANSCRIPT EDITOR.
    def handle_editor_char(self, ch: str):
        if not ch or ord(ch) < 32 or ord(ch) == 127:
            return
        self._insert_text_at_caret(ch)


    # PROCESSES EDITING, NAVIGATION, AND CLIPBOARD KEYS IN THE EDITOR.
    def handle_editor_key(self, vk: int, shift: bool, ctrl: bool):
        raw = self._transcript_raw_text
        lo, hi = self._selection_range()
        has_sel = lo != hi

        if ctrl:
            key_ch = chr(vk) if 65 <= vk <= 90 else ""
            if key_ch == "A":
                self._sel_anchor_raw = 0
                self._caret_raw = len(raw)
                self._blink_epoch = time.perf_counter()
                return
            if key_ch == "C":
                if has_sel:
                    try:
                        dpg.set_clipboard_text(raw[lo:hi])
                    except Exception:
                        pass
                return
            if key_ch == "X":
                if has_sel:
                    try:
                        dpg.set_clipboard_text(raw[lo:hi])
                    except Exception:
                        pass
                    self._replace_range(lo, hi, "")
                return
            if key_ch == "V":
                try:
                    clip = dpg.get_clipboard_text() or ""
                except Exception:
                    clip = ""
                if clip:
                    clip = clip.replace("\r\n", "\n").replace("\r", "\n")
                    self._insert_text_at_caret(clip)
                return

        if vk == _VK_RETURN:
            self._insert_text_at_caret("\n")
        elif vk == _VK_BACK:
            if has_sel:
                self._replace_range(lo, hi, "")
            elif self._caret_raw > 0:
                self._replace_range(self._caret_raw - 1, self._caret_raw, "")
        elif vk == _VK_DELETE:
            if has_sel:
                self._replace_range(lo, hi, "")
            elif self._caret_raw < len(raw):
                self._replace_range(self._caret_raw, self._caret_raw + 1, "")
        elif vk == _VK_LEFT:
            new_pos = lo if (has_sel and not shift) else max(0, self._caret_raw - 1)
            self._move_caret(new_pos, extend=shift)
        elif vk == _VK_RIGHT:
            new_pos = hi if (has_sel and not shift) else min(len(raw), self._caret_raw + 1)
            self._move_caret(new_pos, extend=shift)
        elif vk in (_VK_UP, _VK_DOWN):
            self._move_caret_vertical(-1 if vk == _VK_UP else 1, extend=shift)
        elif vk == _VK_HOME:
            if ctrl:
                self._move_caret(0, extend=shift)
            else:
                bounds = wrapped_line_bounds(self._transcript_wrapped_text)
                w_idx = raw_to_wrapped_index(self._caret_raw, self._transcript_wrap_map)
                li, _ = wrapped_index_to_line_col(w_idx, bounds)
                target_w = bounds[li][0]
                self._move_caret(self._transcript_wrap_map[target_w], extend=shift)
        elif vk == _VK_END:
            if ctrl:
                self._move_caret(len(raw), extend=shift)
            else:
                bounds = wrapped_line_bounds(self._transcript_wrapped_text)
                w_idx = raw_to_wrapped_index(self._caret_raw, self._transcript_wrap_map)
                li, _ = wrapped_index_to_line_col(w_idx, bounds)
                target_w = bounds[li][1]
                self._move_caret(self._transcript_wrap_map[target_w], extend=shift)


    # DRAINS QUEUED EDITOR INPUT EVENTS (CHARS AND KEYS).
    def _drain_editor_input_queue(self):
        while self._editor_input_queue:
            kind, data = self._editor_input_queue.popleft()
            if kind == "char":
                self.handle_editor_char(data)
            elif kind == "key":
                vk, shift, ctrl = data
                self.handle_editor_key(vk, shift, ctrl)


    # CONVERTS A MOUSE POSITION TO A RAW TEXT INDEX.
    def _mouse_pos_to_raw_index(self, mx: float, my: float) -> int:
        if not dpg.does_item_exist("asr_left_scroll"):
            return len(self._transcript_raw_text)
        try:
            rmin = dpg.get_item_rect_min("asr_transcript_view")
        except Exception:
            return len(self._transcript_raw_text)
        if not rmin:
            return len(self._transcript_raw_text)
        local_x = mx - rmin[0]
        local_y = my - rmin[1]
        line_h = self._transcript_line_height()
        bounds = wrapped_line_bounds(self._transcript_wrapped_text)
        if not bounds:
            return 0
        li = max(0, min(len(bounds) - 1, int(local_y // line_h)))
        ls, le = bounds[li]
        col = x_to_column(self._transcript_wrapped_text[ls:le], local_x, self._measure_transcript_width)
        w_idx = ls + col
        return self._transcript_wrap_map[min(w_idx, len(self._transcript_wrap_map) - 1)]


    # POLLS MOUSE STATE FOR CARET PLACEMENT, DRAG-SELECTION, AND FOCUS.
    def _poll_editor_mouse(self):
        if not getattr(self, "_dpg_context_ready", False):
            return
        if not dpg.does_item_exist("asr_left_scroll"):
            return
        if getattr(self, "_history_open", False):
            self._editor_focused = False
            self._editor_dragging = False
            return

        if dpg.is_mouse_button_clicked(dpg.mvMouseButton_Left):
            over_clear = dpg.does_item_exist("btn_asr_clear") and dpg.is_item_shown("btn_asr_clear") and dpg.is_item_hovered("btn_asr_clear")
            if not over_clear and dpg.is_item_hovered("asr_left_scroll"):
                self._editor_focused = True
                mx, my = dpg.get_mouse_pos(local=False)
                idx = self._mouse_pos_to_raw_index(mx, my)
                self._move_caret(idx, extend=False)
                self._editor_dragging = True
            elif not over_clear:
                self._editor_focused = False
                self._editor_dragging = False

        if self._editor_focused and dpg.is_mouse_button_double_clicked(dpg.mvMouseButton_Left):
            if dpg.is_item_hovered("asr_left_scroll"):
                raw = self._transcript_raw_text
                idx = self._caret_raw
                start = idx
                while start > 0 and not raw[start - 1].isspace():
                    start -= 1
                end = idx
                while end < len(raw) and not raw[end].isspace():
                    end += 1
                self._sel_anchor_raw = start
                self._caret_raw = end
                self._editor_dragging = False
                self._blink_epoch = time.perf_counter()

        if self._editor_dragging:
            if dpg.is_mouse_button_down(dpg.mvMouseButton_Left):
                mx, my = dpg.get_mouse_pos(local=False)
                idx = self._mouse_pos_to_raw_index(mx, my)
                if idx != self._caret_raw:
                    self._move_caret(idx, extend=True)
            else:
                self._editor_dragging = False