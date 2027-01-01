"""Transcript text state, word wrapping, measurement and stream reveal.

Mixin for :class:`AsrEditorMixin`: owns the raw/wrapped transcript text,
the width / line-height measurement helpers and the typewriter reveal.
"""


import time

import dearpygui.dearpygui as dpg

from ..textutils.text_wrap import wrap_text_with_map


class _EditorTextMixin:
    """Transcript text / wrapping / measurement methods (mixed into AsrEditorMixin)."""

    # SETS THE RAW TRANSCRIPT TEXT, UPDATES WRAPPING, CARET, AND STREAM REVEAL.
    def _set_transcript_raw(
        self,
        raw_text: str,
        caret_raw: int = 0,
        sel_anchor_raw: int = None,
        scroll_to_caret: bool = False,
        animate: bool = False,
    ):
        max_chars = self._asr_service.config.max_transcript_chars
        if len(raw_text) > max_chars:
            raw_text = raw_text[:max_chars]

        prev_wrapped = self._transcript_wrapped_text
        prev_len = getattr(self, "_displayed_wrapped_len", 0)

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

        animating = False
        if dpg.does_item_exist("asr_transcript_view"):
            if (
                animate
                and len(wrapped) > prev_len
                and wrapped.startswith(prev_wrapped)
            ):
                animating = True
                self._stream_reveal_active = True
                self._stream_reveal_target = len(wrapped)
                self._stream_reveal_now = prev_len
                self._stream_reveal_t = time.perf_counter()
                self._displayed_wrapped_len = prev_len
                dpg.set_value("asr_transcript_view", wrapped[:prev_len])
            else:
                self._stream_reveal_active = False
                self._displayed_wrapped_len = len(wrapped)
                dpg.set_value("asr_transcript_view", wrapped)
            dpg.show_item("asr_transcript_view")
        else:
            self._displayed_wrapped_len = len(wrapped)
        self._sync_input_state(raw_text)
        if scroll_to_caret and not animating:
            self._pending_scroll_to_caret = True
            self._ensure_caret_visible()


    # TYPES OUT PENDING STREAMING TEXT ONE FRAME-STEP AT A TIME.
    def _advance_stream_reveal(self):
        if not getattr(self, "_stream_reveal_active", False):
            return
        if not dpg.does_item_exist("asr_transcript_view"):
            self._stream_reveal_active = False
            return
        wrapped = self._transcript_wrapped_text
        now = time.perf_counter()
        dt = max(0.0, now - float(self._stream_reveal_t))
        self._stream_reveal_t = now
        step = max(1, int(round(float(self._stream_reveal_cps) * dt)))
        self._stream_reveal_now = min(
            int(self._stream_reveal_target),
            int(self._stream_reveal_now) + step,
        )
        self._displayed_wrapped_len = self._stream_reveal_now
        try:
            dpg.set_value("asr_transcript_view", wrapped[: self._stream_reveal_now])
        except Exception:
            self._stream_reveal_active = False
            self._displayed_wrapped_len = len(wrapped)
            return
        self._pending_scroll_to_caret = True
        if self._stream_reveal_now >= int(self._stream_reveal_target):
            self._stream_reveal_active = False
            self._caret_raw = len(self._transcript_raw_text)
            self._sel_anchor_raw = self._caret_raw
            self._blink_epoch = time.perf_counter()


    # RETURNS USABLE INNER LINE WIDTH (EXCLUDING PADDING & SCROLLBAR) FOR THE LEFT BOX.
    def _transcript_wrap_width(self) -> float:
        metrics = getattr(self, "_metrics", None)
        if not metrics:
            return 280.0
        box_w = max(self.s(80), metrics["left_w"] - self.s(54))
        return float(max(self.s(40), box_w - self.s(16)))


    # RETURNS THE LINE HEIGHT FOR THE TRANSCRIPT FONT.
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


    # MEASURES THE WIDTH OF A TEXT SNIPPET IN PIXELS.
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


    # WRAPS THE RAW TRANSCRIPT TEXT AND RETURNS THE WRAPPED TEXT AND MAP.
    def _wrap_transcript_text(self, raw_text: str):
        return wrap_text_with_map(
            raw_text,
            self._transcript_wrap_width(),
            self._measure_transcript_width,
        )


    # RE-WRAPS EXISTING TRANSCRIPT TEXT WHEN THE WINDOW IS RESIZED.
    def _rewrap_transcript_for_current_width(self):
        if not self._transcript_raw_text:
            return
        wrapped, raw_map = self._wrap_transcript_text(self._transcript_raw_text)
        self._transcript_wrapped_text = wrapped
        self._transcript_wrap_map = raw_map
        self._last_sel_signature = None
        if dpg.does_item_exist("asr_transcript_view"):
            dpg.set_value("asr_transcript_view", wrapped)