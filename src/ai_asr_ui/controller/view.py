"""
AI ASR UI Controller - DearPyGui render helpers.

Applies controller state to DearPyGui items: the capsule switch & mic halo,
language button labels, character counter, latency readout, footer status, and
the translation / input-state panes. Split verbatim out of the original
``controller`` module.
"""

import dearpygui.dearpygui as dpg

from ..domain.languages import language_name
from ..domain.models import RecordingState
from ..asr_constants import (
    _HALO_DISABLED,
    _HALO_IDLE,
    _HALO_RECORDING,
    _HALO_TRANSCRIBING,
    _SWITCH_OFF_BORDER,
    _SWITCH_OFF_FILL,
    _SWITCH_ON_BORDER,
    _SWITCH_ON_FILL,
)


class AsrViewMixin:
    """DearPyGui render helpers that apply controller state to UI items."""

    def set_translation_text(self, text: str):
        """Updates the word-wrapped translation output pane and toggles placeholder."""
        clean = text or ""
        has_text = len(clean.strip()) > 0
        if dpg.does_item_exist("asr_translation_view"):
            dpg.set_value("asr_translation_view", clean)
        if dpg.does_item_exist("asr_right_scroll"):
            if has_text:
                dpg.show_item("asr_right_scroll")
            else:
                dpg.hide_item("asr_right_scroll")
        if dpg.does_item_exist("asr_right_placeholder"):
            if has_text:
                dpg.hide_item("asr_right_placeholder")
            else:
                dpg.show_item("asr_right_placeholder")
        if dpg.does_item_exist("asr_right_dot_wrap"):
            if has_text:
                dpg.hide_item("asr_right_dot_wrap")
            else:
                dpg.show_item("asr_right_dot_wrap")

    def _sync_input_state(self, text: str):
        """Updates placeholder/clear-button visibility and character counter."""
        has_text = len(text) > 0
        if dpg.does_item_exist("asr_left_placeholder"):
            if has_text:
                dpg.hide_item("asr_left_placeholder")
            else:
                dpg.show_item("asr_left_placeholder")
        if dpg.does_item_exist("btn_asr_clear"):
            if has_text:
                dpg.show_item("btn_asr_clear")
            else:
                dpg.hide_item("btn_asr_clear")
        self._render_counter(len(text))

    # --- UI rendering helpers ----------------------------------------------

    def _asr_control_geom(self):
        """Returns the left-pane control geometry in capsule-local coordinates, or None."""
        metrics = getattr(self, "_metrics", None)
        if not metrics:
            return None
        return self._compute_left_controls_geom(metrics["left_w"], metrics["pane_h"])

    def _asr_switch_geom(self):
        cg = self._asr_control_geom()
        if cg is None:
            return None
        sw_x = cg["sw_x"] - cg["cap_x"]
        sw_y = cg["sw_y"] - cg["cap_y"]
        sw_w, sw_h = cg["sw_w"], cg["sw_h"]
        return {
            "cx_on": sw_x + sw_w - sw_h / 2.0,
            "cx_off": sw_x + sw_h / 2.0,
            "cy": sw_y + sw_h / 2.0,
        }

    def _render_switch(self):
        if not dpg.does_item_exist("asr_sw_track"):
            return
        geom = self._asr_switch_geom()
        if geom is None:
            return
        if self._switch_on:
            dpg.configure_item("asr_sw_track", fill=_SWITCH_ON_FILL, color=_SWITCH_ON_BORDER)
            dpg.configure_item("asr_sw_thumb", center=(geom["cx_on"], geom["cy"]))
            dpg.configure_item("asr_sw_thumb_shadow", center=(geom["cx_on"], geom["cy"] + self.s(0.6)))
        else:
            dpg.configure_item("asr_sw_track", fill=_SWITCH_OFF_FILL, color=_SWITCH_OFF_BORDER)
            dpg.configure_item("asr_sw_thumb", center=(geom["cx_off"], geom["cy"]))
            dpg.configure_item("asr_sw_thumb_shadow", center=(geom["cx_off"], geom["cy"] + self.s(0.6)))

    def _render_mic_state(self):
        if not dpg.does_item_exist("asr_mic_halo"):
            return
        service = getattr(self, "_asr_service", None)
        state = service.state if service is not None else RecordingState.IDLE
        if not self._switch_on:
            halo = _HALO_DISABLED
        elif state == RecordingState.RECORDING:
            halo = _HALO_RECORDING
        elif state == RecordingState.TRANSCRIBING:
            halo = _HALO_TRANSCRIBING
        else:
            halo = _HALO_IDLE
        dpg.configure_item("asr_mic_halo", fill=halo, color=halo)

    def _render_language_buttons(self):
        if dpg.does_item_exist("btn_asr_source_lang"):
            dpg.configure_item("btn_asr_source_lang", label=language_name(self._lang_source))
        if dpg.does_item_exist("btn_asr_target_lang"):
            dpg.configure_item("btn_asr_target_lang", label=language_name(self._lang_target))

    def _render_counter(self, char_count: int):
        if dpg.does_item_exist("asr_char_counter"):
            max_chars = self._asr_service.config.max_transcript_chars
            dpg.set_value("asr_char_counter", f"{char_count} / {max_chars}")

    def _render_latency(self, elapsed_ms: int):
        if dpg.does_item_exist("asr_footer_latency"):
            dpg.set_value("asr_footer_latency", f"Latency: {elapsed_ms} ms")

    def _set_footer_status(self, text: str, color):
        if dpg.does_item_exist("asr_footer_stream"):
            dpg.set_value("asr_footer_stream", text)
            dpg.configure_item("asr_footer_stream", color=color)
