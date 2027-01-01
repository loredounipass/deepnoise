"""Transcript text state, word wrapping, measurement and stream reveal.

Mixin for :class:`AsrEditorMixin`: owns the raw/wrapped transcript text,
the width / line-height measurement helpers and the typewriter reveal.
"""


import time

import dearpygui.dearpygui as dpg

from ..textutils.text_wrap import wrap_text_with_map


class _EditorTextMixin:
    """Transcript text / wrapping / measurement methods (mixed into AsrEditorMixin)."""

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

        # Snapshot what is currently on screen so a streaming append can type
        # the new tail in instead of replacing everything at once.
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
                # Clean streaming append: keep the already-visible text and let
                # _advance_stream_reveal() type the new tail in gradually.
                animating = True
                self._stream_reveal_active = True
                self._stream_reveal_target = len(wrapped)
                self._stream_reveal_now = prev_len
                self._stream_reveal_t = time.perf_counter()
                self._displayed_wrapped_len = prev_len
                dpg.set_value("asr_transcript_view", wrapped[:prev_len])
            else:
                # Not an append (edit / clear / shrink / re-wrap): show fully.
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

    def _advance_stream_reveal(self):
        """Types out pending streaming text one frame-step at a time.

        Called once per render frame. Grows the visible prefix of the wrapped
        transcript toward the full text at ``_stream_reveal_cps`` characters per
        second and follows the typing by scrolling to the bottom. Deactivates
        itself once fully revealed; any non-append edit cancels it.
        """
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
        # Follow the typing through the existing, tested caret-scroll path.
        # (Raw set_y_scroll/get_y_scroll_max calls are avoided on purpose: in
        # headless/test contexts the scroll item is not registered and touching
        # it can fault; _ensure_caret_visible degrades safely instead.)
        self._pending_scroll_to_caret = True
        if self._stream_reveal_now >= int(self._stream_reveal_target):
            self._stream_reveal_active = False
            # Snap caret/selection to the true end once fully revealed.
            self._caret_raw = len(self._transcript_raw_text)
            self._sel_anchor_raw = self._caret_raw
            self._blink_epoch = time.perf_counter()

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
