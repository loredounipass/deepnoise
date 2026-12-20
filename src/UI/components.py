"""
DeepNoise UI Components and Reactive Widgets.
Provides custom toggle rows, status pills, boost button state binders,
and dynamic selection hints.
"""
from typing import List, Optional, Tuple
import dearpygui.dearpygui as dpg

from src.host_api_resolver import selection_hint
from .assets import clean_device_label


def _map_status_color_for_dark_ui(color: Optional[List[int]]) -> Tuple[List[int], Tuple[int, int, int, int]]:
    """Maps internal status RGB colors to crisp dark-UI text & dot colors."""
    if not color or len(color) < 3:
        return [184, 186, 194], (142, 145, 155, 255)
    r, g, b = int(color[0]), int(color[1]), int(color[2])
    # Idle slate [90, 105, 125] -> light secondary #B8BAC2
    if r < 110 and g < 120 and b < 140:
        return [184, 186, 194], (142, 145, 155, 255)
    # Success green [22, 138, 72] -> #7EE2A8
    if g >= 120 and r < 80:
        return [126, 226, 168], (126, 226, 168, 255)
    # Warning amber [195, 115, 15] / [240, 180, 50]
    if r >= 180 and g >= 100 and b < 80:
        return [255, 196, 107], (255, 196, 107, 255)
    # Error crimson [210, 45, 45]
    if r >= 180 and g < 80:
        return [255, 110, 102], (255, 69, 58, 255)
    # Voice test blue [20, 110, 200]
    if b >= 170 and r < 80:
        return [110, 188, 255], (10, 132, 255, 255)
    return [r, g, b], (r, g, b, 255)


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

    def _sync_status_displays(self):
        """Synchronizes visible Main and Settings status lines from active_notice."""
        if not getattr(self, '_ui_built', False) or not dpg.does_item_exist("active_notice"):
            return
        try:
            raw_text = str(dpg.get_value("active_notice") or "")
            cfg = dpg.get_item_configuration("active_notice")
            raw_color = cfg.get("color") if isinstance(cfg, dict) else None
            # Convert DPG normalized float color if needed
            if raw_color and len(raw_color) >= 3 and max(raw_color[:3]) <= 1.0:
                raw_color = [int(round(c * 255)) for c in raw_color[:3]]
            else:
                raw_color = [int(c) for c in raw_color[:3]] if raw_color else None

            state_key = (raw_text, tuple(raw_color) if raw_color else None)
            if getattr(self, "_last_synced_status", None) == state_key:
                return
            self._last_synced_status = state_key

            clean_text = raw_text
            for prefix in ("● ", "▲ ", "◌ "):
                if clean_text.startswith(prefix):
                    clean_text = clean_text[len(prefix):]
                    break

            text_color, dot_color = _map_status_color_for_dark_ui(raw_color)
            halo_color = (dot_color[0], dot_color[1], dot_color[2], 65)

            for txt_tag in ("status_text_main", "status_text_settings"):
                if dpg.does_item_exist(txt_tag):
                    dpg.set_value(txt_tag, clean_text)
                    dpg.configure_item(txt_tag, color=text_color)

            for dot_tag, halo_tag in (
                ("status_dot_main_inner", "status_dot_main_halo"),
                ("status_dot_settings_inner", "status_dot_settings_halo"),
            ):
                if dpg.does_item_exist(dot_tag):
                    dpg.configure_item(dot_tag, fill=dot_color, color=dot_color)
                if dpg.does_item_exist(halo_tag):
                    dpg.configure_item(halo_tag, fill=halo_color, color=halo_color)
        except Exception:
            pass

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
            if dpg.does_item_exist("boost_readout"):
                readout_str = "0 dB" if self.mic_boost_db == 0 else f"+{self.mic_boost_db} dB"
                dpg.configure_item("boost_readout", label=readout_str)
        except Exception:
            pass

    def _update_cable_banner(self):
        """Updates the status card and bottom status pill."""
        if self.is_vbcable_installed:
            dpg.set_value("banner_text", "Virtual Mic: Ready for All Voice Apps & Games")
            dpg.configure_item("banner_text", color=[126, 226, 168])
            if hasattr(self, "theme_status_card_ok") and dpg.does_item_exist("status_card"):
                dpg.bind_item_theme("status_card", self.theme_status_card_ok)
            if dpg.does_item_exist("banner_accent_bar_rect"):
                dpg.configure_item("banner_accent_bar_rect", fill=(126, 226, 168, 220), color=(126, 226, 168, 220))
            if dpg.does_item_exist("banner_check_badge"):
                dpg.show_item("banner_check_badge")
            if dpg.does_item_exist("banner_warn_badge"):
                dpg.hide_item("banner_warn_badge")
            if dpg.does_item_exist("banner_eq_pill"):
                dpg.show_item("banner_eq_pill")
            dpg.hide_item("banner_install_btn")
            dpg.configure_item("banner_install_btn", enabled=False)
            if dpg.does_item_exist("banner_how_to_use_btn"):
                dpg.hide_item("banner_how_to_use_btn")
                dpg.configure_item("banner_how_to_use_btn", enabled=False)
            self._set_voice_test_button_state(not self.is_running)
            if not self.is_running:
                self.set_status_pill(self._get_idle_status(), self._get_idle_color())
        else:
            dpg.set_value("banner_text", "Driver not installed")
            dpg.configure_item("banner_text", color=[255, 196, 107])
            if hasattr(self, "theme_status_card_warn") and dpg.does_item_exist("status_card"):
                dpg.bind_item_theme("status_card", self.theme_status_card_warn)
            if dpg.does_item_exist("banner_accent_bar_rect"):
                dpg.configure_item("banner_accent_bar_rect", fill=(255, 196, 107, 220), color=(255, 196, 107, 220))
            if dpg.does_item_exist("banner_check_badge"):
                dpg.hide_item("banner_check_badge")
            if dpg.does_item_exist("banner_warn_badge"):
                dpg.show_item("banner_warn_badge")
            if dpg.does_item_exist("banner_eq_pill"):
                dpg.hide_item("banner_eq_pill")
            dpg.show_item("banner_install_btn")
            dpg.configure_item("banner_install_btn", enabled=True)
            if dpg.does_item_exist("banner_how_to_use_btn"):
                dpg.hide_item("banner_how_to_use_btn")
                dpg.configure_item("banner_how_to_use_btn", enabled=False)
            self._set_voice_test_button_state(False)
            if not self.is_running:
                self.set_status_pill(self._get_idle_status(), self._get_idle_color())
        self._sync_status_displays()

    def _update_toggle_ui(self, tag: str, is_on: bool):
        """Refreshes the visual switch track, knob, and left icon well colors."""
        if getattr(self, '_ui_built', False) is not True:
            return
        bg_tag = f"{tag}_sw_bg"
        knob_tag = f"{tag}_sw_knob"
        txt_tag = f"{tag}_sw_txt"
        icon_rect_tag = f"{tag}_icon_rect"
        icon_img_tag = f"{tag}_icon_img"
        try:
            if not dpg.does_item_exist(bg_tag) or not dpg.does_item_exist(knob_tag):
                return

            w = self.s(40)
            r = self.s(11)

            if is_on:
                bg_fill = (0, 112, 224)
                bg_border = (32, 132, 236)
                knob_center = (w - r, r)
                knob_fill = (255, 255, 255)
                txt_color = [245, 245, 247]
                well_fill = (22, 49, 82, 230)
                well_border = (26, 98, 178, 220)
                icon_tint = (245, 245, 247, 255)
            else:
                bg_fill = (61, 65, 76)
                bg_border = (78, 83, 96)
                knob_center = (r, r)
                knob_fill = (30, 32, 37)
                txt_color = [235, 236, 242]
                well_fill = (42, 45, 53, 240)
                well_border = (64, 68, 79, 210)
                icon_tint = (184, 186, 194, 255)

            dpg.configure_item(bg_tag, fill=bg_fill, color=bg_border)
            dpg.configure_item(knob_tag, center=knob_center, fill=knob_fill, color=knob_fill)
            if dpg.does_item_exist(txt_tag):
                dpg.configure_item(txt_tag, color=txt_color)
            if dpg.does_item_exist(icon_rect_tag):
                dpg.configure_item(icon_rect_tag, fill=well_fill, color=well_border)
            if dpg.does_item_exist(icon_img_tag):
                dpg.configure_item(icon_img_tag, color=icon_tint)
        except Exception:
            pass

    def _add_card_toggle_row(
        self,
        tag: str,
        label: str,
        initial_value: bool,
        on_click,
        icon_tex_tag: str,
        wrap_width: int,
        row_height: int,
        show: bool = True,
    ):
        """Builds a card toggle row matching the dark UI: left icon well, wrapped label, right switch."""
        w = self.s(40)
        h = self.s(22)
        r = self.s(11)
        knob_r = self.s(7.5)

        bg_tag = f"{tag}_sw_bg"
        knob_tag = f"{tag}_sw_knob"
        dl_tag = f"{tag}_sw_dl"
        txt_tag = f"{tag}_sw_txt"
        handler_tag = f"{tag}_sw_handler"
        row_tag = f"{tag}_sw_row"

        if initial_value:
            bg_fill = (0, 112, 224)
            bg_border = (32, 132, 236)
            knob_center = (w - r, r)
            knob_fill = (255, 255, 255)
            txt_color = [245, 245, 247]
            well_fill = (22, 49, 82, 230)
            well_border = (26, 98, 178, 220)
            icon_tint = (245, 245, 247, 255)
        else:
            bg_fill = (61, 65, 76)
            bg_border = (78, 83, 96)
            knob_center = (r, r)
            knob_fill = (30, 32, 37)
            txt_color = [235, 236, 242]
            well_fill = (42, 45, 53, 240)
            well_border = (64, 68, 79, 210)
            icon_tint = (184, 186, 194, 255)

        with dpg.child_window(
            tag=row_tag,
            width=-1,
            height=row_height,
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            always_use_window_padding=True,
            show=show,
        ):
            with dpg.table(
                header_row=False,
                policy=dpg.mvTable_SizingStretchProp,
                borders_innerV=False,
                borders_outerV=False,
                borders_innerH=False,
                borders_outerH=False,
            ):
                dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(36))
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(44))
                with dpg.table_row():
                    # Left 28x28 rounded icon well
                    box_dim = self.s(28)
                    with dpg.drawlist(width=box_dim, height=box_dim, tag=f"{tag}_icon_box"):
                        dpg.draw_rectangle(
                            (0, 0),
                            (box_dim, box_dim),
                            rounding=self.s(6),
                            fill=well_fill,
                            color=well_border,
                            tag=f"{tag}_icon_rect",
                        )
                        if dpg.does_item_exist(icon_tex_tag):
                            pad = self.s(6)
                            dpg.draw_image(
                                icon_tex_tag,
                                (pad, pad),
                                (box_dim - pad, box_dim - pad),
                                color=icon_tint,
                                tag=f"{tag}_icon_img",
                            )

                    # Middle label
                    with dpg.group(tag=f"{tag}_lbl_grp"):
                        if wrap_width > 0 and len(label) < 42:
                            dpg.add_spacer(height=self.s(4))
                        dpg.add_text(label, color=txt_color, tag=txt_tag, wrap=wrap_width)
                    dpg.bind_item_theme(f"{tag}_lbl_grp", self.theme_status_text_group)

                    # Right toggle switch (vertically centered for 1-line or 2-line labels)
                    with dpg.group(tag=f"{tag}_sw_grp"):
                        sw_top_pad = self.s(7) if row_height >= self.s(48) else self.s(3)
                        dpg.add_spacer(height=sw_top_pad)
                        with dpg.drawlist(width=w, height=h, tag=dl_tag):
                            dpg.draw_rectangle((0, 0), (w, h), rounding=r, fill=bg_fill, color=bg_border, tag=bg_tag)
                            dpg.draw_circle(knob_center, knob_r, fill=knob_fill, color=knob_fill, tag=knob_tag)
                    dpg.bind_item_theme(f"{tag}_sw_grp", self.theme_status_text_group)

        dpg.bind_item_theme(row_tag, self.theme_toggle_row)

        with dpg.item_handler_registry(tag=handler_tag):
            dpg.add_item_clicked_handler(button=dpg.mvMouseButton_Left, callback=lambda s, a: on_click())
        dpg.bind_item_handler_registry(dl_tag, handler_tag)
        dpg.bind_item_handler_registry(txt_tag, handler_tag)
        dpg.bind_item_handler_registry(f"{tag}_icon_box", handler_tag)

    def _add_toggle_row(self, tag: str, label: str, initial_value: bool, on_click, show: bool = True):
        """Builds a compact toggle switch row (used for Voice Test AI toggle)."""
        w = self.s(40)
        h = self.s(22)
        r = self.s(11)
        knob_r = self.s(7.5)

        bg_tag = f"{tag}_sw_bg"
        knob_tag = f"{tag}_sw_knob"
        dl_tag = f"{tag}_sw_dl"
        txt_tag = f"{tag}_sw_txt"
        handler_tag = f"{tag}_sw_handler"

        if initial_value:
            bg_fill = (0, 112, 224)
            bg_border = (32, 132, 236)
            knob_center = (w - r, r)
            knob_fill = (255, 255, 255)
            txt_color = [245, 245, 247]
        else:
            bg_fill = (61, 65, 76)
            bg_border = (78, 83, 96)
            knob_center = (r, r)
            knob_fill = (30, 32, 37)
            txt_color = [235, 236, 242]

        with dpg.group(horizontal=True, tag=f"{tag}_sw_row", show=show):
            with dpg.drawlist(width=w, height=h, tag=dl_tag):
                dpg.draw_rectangle((0, 0), (w, h), rounding=r, fill=bg_fill, color=bg_border, tag=bg_tag)
                dpg.draw_circle(knob_center, knob_r, fill=knob_fill, color=knob_fill, tag=knob_tag)
            dpg.add_spacer(width=self.s(8))
            dpg.add_text(label, color=txt_color, tag=txt_tag)

        with dpg.item_handler_registry(tag=handler_tag):
            dpg.add_item_clicked_handler(button=dpg.mvMouseButton_Left, callback=lambda s, a: on_click())
        dpg.bind_item_handler_registry(dl_tag, handler_tag)
        dpg.bind_item_handler_registry(txt_tag, handler_tag)
