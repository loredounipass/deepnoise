"""
AI ASR UI Controller - wrapped transcript text editor.

The custom word-wrapped transcript surface: caret & selection state, keyboard /
mouse editing, clipboard handling, caret visibility, and the wrapping & text
measurement helpers. Split verbatim out of the original ``controller`` module.
"""

import time

import dearpygui.dearpygui as dpg

from .text_wrap import (
    raw_to_wrapped_index,
    wrap_text_with_map,
    wrapped_index_to_line_col,
    wrapped_line_bounds,
    x_to_column,
)
from .asr_constants import (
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


class AsrEditorMixin:
    """The wrapped transcript text editor: caret, selection, editing, and wrapping."""

    # --- wrapped text editor core ------------------------------------------

    def _set_transcript_raw(
        self,
        raw_text: str,
        caret_raw: int = 0,
        sel_anchor_raw: int = None,
        scroll_to_caret: bool = False,
    ):
        max_chars = self._asr_service.config.max_transcript_chars
        if len(raw_text) > max_chars:
            raw_text = raw_text[:max_chars]

        wrapped, raw_map = self._wrap_transcript_text(raw_text)
        self._transcript_raw_text = raw_text
        self._transcript_wrapped_text = wrapped
        self._transcript_wrap_map = raw_map

        clamped_caret = max(0, min(caret_raw, len(raw_text)))
        self._caret_raw = clamped_caret
        self._sel_anchor_raw = (
            clamped_caret
            if sel_anchor_raw is None
            else max(0, min(sel_anchor_raw, len(raw_text)))
        )
        self._blink_epoch = time.perf_counter()

        if dpg.does_item_exist("asr_transcript_view"):
            dpg.set_value("asr_transcript_view", wrapped)
            dpg.show_item("asr_transcript_view")
        self._sync_input_state(raw_text)
        if scroll_to_caret:
            self._pending_scroll_to_caret = True
            self._ensure_caret_visible()

    def _selection_range(self):
        lo = min(self._caret_raw, self._sel_anchor_raw)
        hi = max(self._caret_raw, self._sel_anchor_raw)
        return lo, hi

    def _replace_range(self, start: int, end: int, replacement: str):
        raw = self._transcript_raw_text
        max_chars = self._asr_service.config.max_transcript_chars
        room = max(0, max_chars - (len(raw) - (end - start)))
        clipped = replacement[:room]
        new_raw = raw[:start] + clipped + raw[end:]
        new_caret = start + len(clipped)
        self._set_transcript_raw(new_raw, caret_raw=new_caret, scroll_to_caret=True)

    def _insert_text_at_caret(self, text_in: str):
        lo, hi = self._selection_range()
        self._replace_range(lo, hi, text_in)

    def handle_editor_char(self, ch: str):
        """Processes a typed character inside the wrapped transcript editor."""
        if not ch or ord(ch) < 32 or ord(ch) == 127:
            return
        self._insert_text_at_caret(ch)

    def handle_editor_key(self, vk: int, shift: bool, ctrl: bool):
        """Processes editing, navigation, and clipboard keys in the editor."""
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

    def _move_caret(self, new_raw_pos: int, extend: bool = False):
        clamped = max(0, min(new_raw_pos, len(self._transcript_raw_text)))
        self._caret_raw = clamped
        if not extend:
            self._sel_anchor_raw = clamped
        self._blink_epoch = time.perf_counter()
        self._ensure_caret_visible()

    def _move_caret_vertical(self, delta_lines: int, extend: bool = False):
        wrapped = self._transcript_wrapped_text
        bounds = wrapped_line_bounds(wrapped)
        w_idx = raw_to_wrapped_index(self._caret_raw, self._transcript_wrap_map)
        li, col = wrapped_index_to_line_col(w_idx, bounds)
        target_li = max(0, min(len(bounds) - 1, li + delta_lines))
        if target_li == li:
            return
        cur_line = wrapped[bounds[li][0] : bounds[li][1]]
        target_x = self._measure_transcript_width(cur_line[:col])
        tgt_line = wrapped[bounds[target_li][0] : bounds[target_li][1]]
        tgt_col = x_to_column(tgt_line, target_x, self._measure_transcript_width)
        target_w = bounds[target_li][0] + tgt_col
        self._move_caret(self._transcript_wrap_map[target_w], extend=extend)

    def _drain_editor_input_queue(self):
        while self._editor_input_queue:
            kind, data = self._editor_input_queue.popleft()
            if kind == "char":
                self.handle_editor_char(data)
            elif kind == "key":
                vk, shift, ctrl = data
                self.handle_editor_key(vk, shift, ctrl)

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

    def _ensure_caret_visible(self):
        if not getattr(self, "_dpg_context_ready", False):
            return
        if not dpg.does_item_exist("asr_left_scroll"):
            return
        try:
            scroll_h = float(dpg.get_item_rect_size("asr_left_scroll")[1])
            cur_scroll = float(dpg.get_y_scroll("asr_left_scroll"))
            max_scroll = float(dpg.get_y_scroll_max("asr_left_scroll"))
        except Exception:
            return
        if scroll_h <= 0:
            return
        bounds = wrapped_line_bounds(self._transcript_wrapped_text)
        w_idx = raw_to_wrapped_index(self._caret_raw, self._transcript_wrap_map)
        li, _ = wrapped_index_to_line_col(w_idx, bounds)
        line_h = self._transcript_line_height()
        top_y = li * line_h
        bot_y = top_y + line_h + self.s(4)
        if top_y < cur_scroll:
            dpg.set_y_scroll("asr_left_scroll", max(0.0, top_y))
        elif bot_y > cur_scroll + scroll_h:
            dpg.set_y_scroll("asr_left_scroll", min(max_scroll, bot_y - scroll_h))

    def _editor_scroll_rect(self):
        """Returns ``(x0, y0, width, height)`` of the ``asr_left_scroll`` viewport in screen pixels.

        This is the clip region used to hide the caret/selection when they fall
        outside the visible transcript area. It is anchored to the *real* rendered
        geometry rather than a hardcoded layout formula: the previous formula sat
        1px to the right of the actual text origin, so the caret resting at column
        0 (empty box / start of a line) was culled and only became visible after
        typing a character.

        DearPyGui only exposes ``rect_min``/``rect_max`` for text & draw items, not
        for windows, so the viewport origin is recovered from the transcript text's
        own absolute rect plus the current vertical scroll (the text scrolls inside
        a fixed window). There is no horizontal scrolling (the text is wrapped), so
        the text's left edge is the viewport's left edge. The layout formula is kept
        only as a fallback for the first frames before anything is rendered.
        """
        if dpg.does_item_exist("asr_left_scroll") and dpg.does_item_exist("asr_transcript_view"):
            try:
                text_min = dpg.get_item_rect_min("asr_transcript_view")
                rsize = dpg.get_item_rect_size("asr_left_scroll")
                if text_min and rsize:
                    scroll_y = float(dpg.get_y_scroll("asr_left_scroll"))
                    x0 = float(text_min[0])
                    y0 = float(text_min[1]) + scroll_y
                    return x0, y0, float(rsize[0]), float(rsize[1])
            except Exception:
                pass
        m = getattr(self, "_metrics", None)
        if not m:
            return None
        cg = self._compute_left_controls_geom(m["left_w"], m["pane_h"])
        x0 = float(m["bezel_pad"] + 1 + self.s(16))
        y0 = float(m["bezel_pad"] + 1 + m["y_panes"] + self.s(14))
        w = float(max(self.s(80), m["left_w"] - self.s(54)))
        h = float(max(self.s(40), cg["div_y"] - self.s(28)))
        return x0, y0, w, h

    def _render_editor_caret_and_selection(self):
        if not getattr(self, "_dpg_context_ready", False):
            return
        if not dpg.does_item_exist("asr_caret_line"):
            return
        if not self._editor_focused or getattr(self, "_history_open", False):
            dpg.configure_item("asr_caret_line", show=False)
            self._clear_selection_rects()
            return

        scroll_rect = self._editor_scroll_rect()
        if scroll_rect is None:
            return
        try:
            text_min = dpg.get_item_rect_min("asr_transcript_view")
        except Exception:
            return
        if not text_min:
            return

        clip_left, clip_top, scroll_w, scroll_h = scroll_rect
        clip_right = clip_left + scroll_w
        clip_bot = clip_top + scroll_h
        line_h = self._transcript_line_height()
        wrapped = self._transcript_wrapped_text
        bounds = wrapped_line_bounds(wrapped)

        # 1. Selection highlight rects
        lo_raw, hi_raw = self._selection_range()
        if lo_raw < hi_raw:
            w_lo = raw_to_wrapped_index(lo_raw, self._transcript_wrap_map)
            w_hi = raw_to_wrapped_index(hi_raw, self._transcript_wrap_map)
            sig = (w_lo, w_hi, text_min[0], text_min[1], clip_top, clip_bot, wrapped)
            if sig != self._last_sel_signature:
                self._clear_selection_rects()
                for li, (ls, le) in enumerate(bounds):
                    if le < w_lo or ls > w_hi:
                        continue
                    s_col = max(0, w_lo - ls)
                    e_col = min(le - ls, w_hi - ls)
                    if e_col <= s_col and li < len(bounds) - 1 and w_hi > le:
                        # Highlight trailing newline space on wrapped/newline break
                        e_x_extra = self.s(5)
                    else:
                        e_x_extra = 0
                    line_txt = wrapped[ls:le]
                    x0 = float(text_min[0]) + self._measure_transcript_width(line_txt[:s_col])
                    x1 = float(text_min[0]) + self._measure_transcript_width(line_txt[:e_col]) + e_x_extra
                    y0 = float(text_min[1]) + li * line_h
                    y1 = y0 + line_h
                    cy0 = max(clip_top, y0)
                    cy1 = min(clip_bot, y1)
                    if cy1 > cy0 and x1 > x0:
                        dpg.draw_rectangle(
                            (max(clip_left, x0), cy0),
                            (min(clip_right, x1), cy1),
                            fill=(0, 102, 204, 55),
                            color=(0, 102, 204, 0),
                            parent="asr_sel_layer",
                        )
                self._last_sel_signature = sig
        else:
            self._clear_selection_rects()

        # 2. Blinking caret
        blink_on = ((time.perf_counter() - self._blink_epoch) % 1.06) < 0.53
        if not blink_on:
            dpg.configure_item("asr_caret_line", show=False)
            return

        w_caret = raw_to_wrapped_index(self._caret_raw, self._transcript_wrap_map)
        li, col = wrapped_index_to_line_col(w_caret, bounds)
        ls, le = bounds[li]
        cx = float(text_min[0]) + self._measure_transcript_width(wrapped[ls:ls + col])
        cy0 = float(text_min[1]) + li * line_h + self.s(1)
        cy1 = cy0 + line_h - self.s(2)
        if cy1 <= clip_top or cy0 >= clip_bot or cx < clip_left or cx > clip_right:
            dpg.configure_item("asr_caret_line", show=False)
            return
        dpg.configure_item(
            "asr_caret_line",
            p1=(cx, max(clip_top, cy0)),
            p2=(cx, min(clip_bot, cy1)),
            show=True,
        )

    def _clear_selection_rects(self):
        if self._last_sel_signature is None and not dpg.does_item_exist("asr_sel_layer"):
            return
        self._last_sel_signature = None
        if dpg.does_item_exist("asr_sel_layer"):
            dpg.delete_item("asr_sel_layer", children_only=True)

    # --- wrapping & measurements -------------------------------------------

    def _transcript_wrap_width(self) -> float:
        """Returns usable inner line width (excluding padding & scrollbar) for the left box."""
        metrics = getattr(self, "_metrics", None)
        if not metrics:
            return 280.0
        box_w = max(self.s(80), metrics["left_w"] - self.s(54))
        return float(max(self.s(40), box_w - self.s(16)))

    def _transcript_line_height(self) -> float:
        if getattr(self, "_dpg_context_ready", False):
            font = getattr(self, "font_transcript", None)
            try:
                sz = dpg.get_text_size("Ay", font=font) if font else dpg.get_text_size("Ay")
                if sz and sz[1] > 0:
                    return float(sz[1])
            except Exception:
                pass
        return float(self.s(18))

    def _measure_transcript_width(self, snippet: str) -> float:
        if not snippet:
            return 0.0
        if getattr(self, "_dpg_context_ready", False):
            font = getattr(self, "font_transcript", None)
            try:
                sz = dpg.get_text_size(snippet, font=font) if font else dpg.get_text_size(snippet)
                if sz and sz[0] > 0:
                    return float(sz[0])
            except Exception:
                pass
        return float(len(snippet) * self.s(9))

    def _wrap_transcript_text(self, raw_text: str):
        return wrap_text_with_map(
            raw_text,
            self._transcript_wrap_width(),
            self._measure_transcript_width,
        )

    def _rewrap_transcript_for_current_width(self):
        """Re-wraps existing transcript text when the window is resized."""
        if not self._transcript_raw_text:
            return
        wrapped, raw_map = self._wrap_transcript_text(self._transcript_raw_text)
        self._transcript_wrapped_text = wrapped
        self._transcript_wrap_map = raw_map
        self._last_sel_signature = None
        if dpg.does_item_exist("asr_transcript_view"):
            dpg.set_value("asr_transcript_view", wrapped)
