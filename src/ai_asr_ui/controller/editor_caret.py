"""Caret / selection state and their on-screen rendering.

Mixin for :class:`AsrEditorMixin`: caret movement, selection ranges,
caret/selection drawing and scroll-into-view.
"""


import time

import dearpygui.dearpygui as dpg

from ..textutils.text_wrap import (
    raw_to_wrapped_index,
    wrapped_index_to_line_col,
    wrapped_line_bounds,
)


class _EditorCaretMixin:
    """Caret / selection / rendering methods (mixed into AsrEditorMixin)."""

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
