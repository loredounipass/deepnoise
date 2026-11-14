"""
DeepNoise UI Components and Reactive Widgets.
Provides custom toggle rows, status pills, boost button state binders,
and dynamic selection hints.
"""
from typing import List, Optional
import dearpygui.dearpygui as dpg

from src.host_api_resolver import selection_hint
from .assets import clean_device_label


class UIComponentsMixin:
    """Mixin for reactive UI components, banners, toggles, and status indicators."""

    def _get_idle_status(self) -> str:
        """Returns the single-line idle status string based on driver and auto_route configuration."""
        if not self.is_vbcable_installed:
            return "▲ Virtual Cable required • Please install driver"
        if self.config.get("auto_route", True):
            return "● Ready • Default Mic Routing ON"
        return "● Ready • Manual Routing Mode"

    def _get_idle_color(self) -> List[int]:
        """Returns the color for the idle status pill."""
        if not self.is_vbcable_installed:
            return [195, 115, 15]  # Warning Amber
        return [90, 105, 125]  # Muted Slate

    def set_status_pill(self, text: str, color: Optional[List[int]] = None):
        """Updates the compact single-line status pill with text and optional color."""
        if not getattr(self, '_ui_built', False) or not dpg.does_item_exist("active_notice"):
            return
        dpg.set_value("active_notice", text)
        if color:
            dpg.configure_item("active_notice", color=color)

    def _update_selection_hint(self, selected_label: Optional[str] = None):
        """Updates the dynamic advisory hint beneath the microphone dropdown."""
        if not getattr(self, '_ui_built', False) or not dpg.does_item_exist("input_selection_hint"):
            return
        label = selected_label or self._get_selected_input_label()
        available = list(self.device_map.keys())
        hint = selection_hint(label, available)
        if hint:
            dpg.set_value("input_selection_hint", f"▲ {hint}")
            dpg.show_item("input_selection_hint")
        else:
            dpg.hide_item("input_selection_hint")

    def _update_boost_buttons_ui(self):
        """Refreshes active/inactive themes across the 0dB to +15dB microphone boost group."""
        if not getattr(self, '_ui_built', False):
            return
        try:
            for b in [0, 5, 10, 15]:
                tag = f"btn_boost_{b}"
                if dpg.does_item_exist(tag):
                    if b == self.mic_boost_db:
                        dpg.bind_item_theme(tag, self.theme_boost_active)
                    else:
                        dpg.bind_item_theme(tag, self.theme_boost_inactive)
        except Exception:
            pass

    def _update_cable_banner(self):
        """Updates the status card and bottom status pill."""
        if self.is_vbcable_installed:
            dpg.set_value("banner_text", "Virtual Mic: Ready for All Voice Apps & Games")
            dpg.configure_item("banner_text", color=[22, 138, 72])
            dpg.hide_item("banner_install_btn")
            dpg.configure_item("banner_install_btn", enabled=False)
            if dpg.does_item_exist("banner_how_to_use_btn"):
                dpg.show_item("banner_how_to_use_btn")
                dpg.configure_item("banner_how_to_use_btn", enabled=True)
            self._set_voice_test_button_state(not self.is_running)
            if not self.is_running:
                self.set_status_pill(self._get_idle_status(), self._get_idle_color())
        else:
            dpg.set_value("banner_text", "Driver not installed")
            dpg.configure_item("banner_text", color=[195, 115, 15])
            dpg.show_item("banner_install_btn")
            dpg.configure_item("banner_install_btn", enabled=True)
            if dpg.does_item_exist("banner_how_to_use_btn"):
                dpg.hide_item("banner_how_to_use_btn")
                dpg.configure_item("banner_how_to_use_btn", enabled=False)
            self._set_voice_test_button_state(False)
            if not self.is_running:
                self.set_status_pill(self._get_idle_status(), self._get_idle_color())

    def _update_toggle_ui(self, tag: str, is_on: bool):
        """Refreshes the visual switch track and knob colors and position."""
        if getattr(self, '_ui_built', False) is not True:
            return
        bg_tag = f"{tag}_sw_bg"
        knob_tag = f"{tag}_sw_knob"
        txt_tag = f"{tag}_sw_txt"
        try:
            if not dpg.does_item_exist(bg_tag) or not dpg.does_item_exist(knob_tag):
                return

            w = self.s(36)
            h = self.s(18)
            r = self.s(9)
            knob_r = self.s(6.5)

            if is_on:
                bg_fill = (0, 122, 255)
                bg_border = (0, 105, 225)
                knob_center = (w - r, r)
                knob_fill = (255, 255, 255)
                txt_color = [15, 23, 42]
            else:
                bg_fill = (200, 212, 226)
                bg_border = (175, 188, 204)
                knob_center = (r, r)
                knob_fill = (255, 255, 255)
                txt_color = [35, 48, 65]

            dpg.configure_item(bg_tag, fill=bg_fill, color=bg_border)
            dpg.configure_item(knob_tag, center=knob_center, fill=knob_fill, color=knob_fill)
            if dpg.does_item_exist(txt_tag):
                dpg.configure_item(txt_tag, color=txt_color)
        except Exception:
            pass

    def _add_toggle_row(self, tag: str, label: str, initial_value: bool, on_click, show: bool = True):
        """Builds a modern toggle switch row with responsive hit area."""
        w = self.s(36)
        h = self.s(18)
        r = self.s(9)
        knob_r = self.s(6.5)

        bg_tag = f"{tag}_sw_bg"
        knob_tag = f"{tag}_sw_knob"
        dl_tag = f"{tag}_sw_dl"
        txt_tag = f"{tag}_sw_txt"
        handler_tag = f"{tag}_sw_handler"

        if initial_value:
            bg_fill = (0, 122, 255)
            bg_border = (0, 105, 225)
            knob_center = (w - r, r)
            knob_fill = (255, 255, 255)
            txt_color = [15, 23, 42]
        else:
            bg_fill = (200, 212, 226)
            bg_border = (175, 188, 204)
            knob_center = (r, r)
            knob_fill = (255, 255, 255)
            txt_color = [35, 48, 65]

        with dpg.group(horizontal=True, tag=f"{tag}_sw_row", show=show):
            with dpg.drawlist(width=w, height=h, tag=dl_tag):
                dpg.draw_rectangle((0, 0), (w, h), rounding=r, fill=bg_fill, color=bg_border, tag=bg_tag)
                dpg.draw_circle(knob_center, knob_r, fill=knob_fill, color=knob_fill, tag=knob_tag)
            dpg.add_spacer(width=self.s(6))
            dpg.add_text(label, color=txt_color, tag=txt_tag)

        with dpg.item_handler_registry(tag=handler_tag):
            dpg.add_item_clicked_handler(button=dpg.mvMouseButton_Left, callback=lambda s, a: on_click())
        dpg.bind_item_handler_registry(dl_tag, handler_tag)
        dpg.bind_item_handler_registry(txt_tag, handler_tag)
