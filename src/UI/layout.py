"""
DeepNoise UI Main Layout Composition Root.
Composes the modular layout mixins into the unified UILayoutMixin and
hosts the top-level window orchestrator and view navigation.
"""
import time

import dearpygui.dearpygui as dpg

from .layout_chrome import LayoutChromeMixin
from .layout_controls import LayoutControlsMixin
from .layout_donations import LayoutDonationsMixin
from .layout_main_view import LayoutMainViewMixin
from .layout_settings_view import LayoutSettingsViewMixin
from .layout_textures import LayoutTexturesMixin
from .layout_viewport import LayoutViewportMixin


class UILayoutMixin(
    LayoutTexturesMixin,
    LayoutChromeMixin,
    LayoutMainViewMixin,
    LayoutSettingsViewMixin,
    LayoutDonationsMixin,
    LayoutControlsMixin,
    LayoutViewportMixin,
):
    """Unified layout mixin composing textures, chrome, views, donations, controls, and viewport."""

    def _build_main_layout(self):
        """Constructs the primary DeepNoise window with sliding Main and Settings views."""
        vp_w, vp_h = self._compute_initial_viewport_size()
        stage_w = vp_w - self.s(8)
        stage_h = vp_h - self.s(8)
        panel_w = stage_w - 2
        panel_h = stage_h - 2
        self._panel_w = panel_w
        self._panel_h = panel_h

        header_h = self.s(48)
        footer_h = self.s(44)
        body_h = max(self.s(300), panel_h - header_h - footer_h - self.s(2))
        needs_scroll = getattr(self, "_viewport_needs_scroll", False)

        # Compatibility state holders (hidden, preserving existing controller/test interfaces)
        self._vad_min = 0.40
        self._vad_max = 0.90
        self._vad_value = max(
            self._vad_min,
            min(self._vad_max, float(self.config.get("vad_threshold", 0.70))),
        )
        self._vad_dragging = False
        self._active_view = "main"
        self._slide_anim = None
        self._donations_slide_anim = None
        self._usdt_copy_feedback_until = 0
        self._how_to_use_step = 0
        self._last_synced_status = None
        self._eq_last_step = 0.0

        with dpg.window(
            tag="main_window",
            no_title_bar=True,
            no_resize=True,
            no_move=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
        ):
            self._build_hidden_state_widgets()

            with dpg.child_window(
                tag="view_stage",
                width=stage_w,
                height=stage_h,
                border=True,
                no_scrollbar=True,
                no_scroll_with_mouse=True,
                always_use_window_padding=True,
            ):
                # ============================================================
                # VIEW 1: MAIN VIEW PANEL
                # ============================================================
                self._build_main_view_panel(header_h, body_h, panel_w, panel_h)

                # ============================================================
                # VIEW 2: SETTINGS VIEW PANEL
                # ============================================================
                self._build_settings_view_panel(header_h, body_h, panel_w, panel_h, needs_scroll)

                # ============================================================
                # VIEW 3: DONATIONS OVERLAY PANEL (slides in over the current view)
                # ============================================================
                self._build_donations_view_panel(header_h, body_h, panel_w, panel_h)

            dpg.bind_item_theme("view_stage", self.theme_stage)

            # Bind fonts
            if self.font_btn:
                dpg.bind_item_font("btn_toggle", self.font_btn)
                dpg.bind_item_font("btn_voice_test", self.font_btn)
            if self.font_notice:
                dpg.bind_item_font("active_notice", self.font_notice)
                dpg.bind_item_font("banner_text", self.font_notice)
                dpg.bind_item_font("status_text_main", self.font_notice)
                dpg.bind_item_font("status_text_settings", self.font_notice)

            # Initialize boost buttons and status displays
            self._update_boost_buttons_ui()
            self._sync_status_displays()

        dpg.bind_item_theme("main_window", self.theme_main_window)

        self._build_viewport_overlay(vp_w)

    def open_settings(self, sender=None, app_data=None):
        """Slides from Main view to Settings view to the left."""
        if not getattr(self, "_ui_built", False):
            return
        if self._active_view == "settings" and self._slide_anim is None:
            return
        w = getattr(self, "_panel_w", self.s(514))
        cur_main_x = 1
        if dpg.does_item_exist("main_view_panel"):
            try:
                cur_main_x = int(dpg.get_item_pos("main_view_panel")[0])
            except Exception:
                cur_main_x = 1
        dpg.show_item("main_view_panel")
        dpg.show_item("settings_view_panel")
        dpg.set_item_pos("main_view_panel", [cur_main_x, 1])
        dpg.set_item_pos("settings_view_panel", [cur_main_x + w, 1])
        self._active_view = "settings"
        self._slide_anim = {
            "start": time.perf_counter(),
            "duration": 0.22,
            "from_x": cur_main_x,
            "to_x": 1 - w,
        }

    def close_settings(self, sender=None, app_data=None):
        """Slides smoothly back from Settings view to Main view."""
        if not getattr(self, "_ui_built", False):
            return
        if self._active_view == "main" and self._slide_anim is None:
            return
        w = getattr(self, "_panel_w", self.s(514))
        cur_main_x = 1 - w
        if dpg.does_item_exist("settings_view_panel"):
            try:
                cur_main_x = int(dpg.get_item_pos("settings_view_panel")[0]) - w
            except Exception:
                cur_main_x = 1 - w
        dpg.show_item("main_view_panel")
        dpg.show_item("settings_view_panel")
        dpg.set_item_pos("main_view_panel", [cur_main_x, 1])
        dpg.set_item_pos("settings_view_panel", [cur_main_x + w, 1])
        self._active_view = "main"
        self._slide_anim = {
            "start": time.perf_counter(),
            "duration": 0.22,
            "from_x": cur_main_x,
            "to_x": 1,
        }
