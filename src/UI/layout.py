"""
DeepNoise UI Main Layout and Viewport Configuration.
Assembles the dark Apple Liquid Glass main and settings views, smooth slide
navigation, custom controls, social footer, and taskbar-aware viewport placement.
"""
import os
import math
import time
import ctypes
from ctypes import wintypes
import threading
import webbrowser

import dearpygui.dearpygui as dpg

from .assets import (
    APP_DIR,
    ICON_PNG_PATH,
    ICON_ICO_PATH,
    _image_to_dpg_texture,
    prepare_social_icon,
    render_ui_icon,
)
from .win32_window import apply_dwm_title_bar, apply_rounded_window_region, user32


HOW_TO_USE_STEPS = [
    (
        "ui_icon_mic",
        "Select your physical microphone under Microphone Input on the main window.",
    ),
    (
        "ui_icon_noise_off",
        "Click CANCEL NOISE to start real-time AI noise suppression.",
    ),
    (
        "ui_icon_headphones",
        "Select DeepNoise Virtual Mic in Discord, Zoom, Teams, or your game audio settings.",
    ),
]


def _open_social_link(url: str):
    """Builds a DPG-safe callback that opens the given URL.

    DPG invokes callbacks with (sender, app_data, user_data), so a lambda
    parameter named like the captured URL would be shadowed by user_data=None.
    """
    def _callback(sender, app_data, user_data=None):
        webbrowser.open(url)
    return _callback


class UILayoutMixin:
    """Mixin for main UI layout structure, textures, slide transitions, and viewport setup."""

    def _load_textures(self):
        """Loads static textures for app icon, social footer icons, and dark UI vector icons."""
        self.has_icon_texture = False
        if os.path.exists(ICON_PNG_PATH):
            try:
                iw, ih, ic, idata = dpg.load_image(ICON_PNG_PATH)
                with dpg.texture_registry(show=False):
                    dpg.add_static_texture(width=iw, height=ih, default_value=idata, tag="app_icon_texture")
                self.has_icon_texture = True
            except Exception as e:
                print(f"[WARN] Failed to load icon texture: {e}")

        # Social icon textures (preserved from root assets)
        self.social_textures = {}
        icon_dim = self.s(22)
        social_assets = {
            "github": ("icon_github", os.path.join(APP_DIR, "assets", "images", "github.jfif")),
            "telegram": ("icon_telegram", os.path.join(APP_DIR, "assets", "images", "telegram.jpg")),
            "tiktok": ("icon_tiktok", os.path.join(APP_DIR, "assets", "images", "tiktok.avif")),
            "instagram": ("icon_instagram", os.path.join(APP_DIR, "assets", "images", "instagram.webp")),
        }
        for kind, (tag, path) in social_assets.items():
            try:
                if not os.path.exists(path):
                    print(f"[WARN] Social icon not found: {path}")
                    continue
                icon_img = prepare_social_icon(path, kind, icon_dim)
                data = _image_to_dpg_texture(icon_img)
                w, h = icon_img.size
                with dpg.texture_registry(show=False):
                    dpg.add_static_texture(width=w, height=h, default_value=data, tag=tag)
                self.social_textures[kind] = tag
            except Exception as e:
                print(f"[WARN] Failed to load {kind} icon texture: {e}")

        # Supersampled dark-theme UI icons
        # Note: toggle row icons (sliders, music, power) use white base so draw_image can tint ON/OFF cleanly
        ui_icon_specs = [
            ("ui_icon_settings", "settings", self.s(14), (184, 186, 194, 255)),
            ("ui_icon_back", "arrow_back", self.s(16), (210, 214, 222, 255)),
            ("ui_icon_tune_badge", "tune_badge", self.s(26), (255, 255, 255, 255)),
            ("ui_icon_win_min", "win_min", self.s(13), (184, 186, 194, 255)),
            ("ui_icon_win_max", "win_max", self.s(13), (184, 186, 194, 255)),
            ("ui_icon_win_close", "win_close", self.s(13), (196, 198, 206, 255)),
            ("ui_icon_check_green", "check_circle", self.s(16), (126, 226, 168, 255)),
            ("ui_icon_warn_amber", "warn_triangle", self.s(16), (255, 196, 107, 255)),
            ("ui_icon_mic", "mic", self.s(15), (184, 186, 194, 255)),
            ("ui_icon_mic_white", "mic", self.s(17), (255, 255, 255, 255)),
            ("ui_icon_sliders", "sliders", self.s(15), (255, 255, 255, 255)),
            ("ui_icon_music", "music_note", self.s(15), (255, 255, 255, 255)),
            ("ui_icon_power", "power", self.s(15), (255, 255, 255, 255)),
            ("ui_icon_headphones", "headphones", self.s(15), (184, 186, 194, 255)),
            ("ui_icon_headphones_white", "headphones", self.s(17), (255, 255, 255, 255)),
            ("ui_icon_boost", "mic_boost", self.s(15), (184, 186, 194, 255)),
            ("ui_icon_eq", "equalizer", self.s(15), (184, 186, 194, 255)),
            ("ui_icon_help", "help_circle", self.s(15), (184, 186, 194, 255)),
            ("ui_icon_noise_off", "noise_off", self.s(15), (184, 186, 194, 255)),
            ("ui_icon_chevron_right", "chevron_right", self.s(13), (255, 255, 255, 255)),
            ("ui_icon_unfold_more", "unfold_more", self.s(16), (184, 186, 194, 255)),
        ]
        with dpg.texture_registry(show=False):
            for tex_tag, kind, sz, col in ui_icon_specs:
                try:
                    img = render_ui_icon(kind, sz, col)
                    data = _image_to_dpg_texture(img)
                    dpg.add_static_texture(width=img.width, height=img.height, default_value=data, tag=tex_tag)
                except Exception as e:
                    print(f"[WARN] Failed to generate UI icon {tex_tag}: {e}")

    def _add_card_icon_well(self, icon_tex_tag: str, tag_prefix: str):
        """Adds a crisp 24x24 dark rounded icon well for card subheader titles."""
        box_dim = self.s(24)
        with dpg.drawlist(width=box_dim, height=box_dim, tag=f"{tag_prefix}_well_dl"):
            dpg.draw_rectangle(
                (0, 0),
                (box_dim, box_dim),
                rounding=self.s(5),
                fill=(42, 45, 53, 245),
                color=(68, 72, 84, 215),
            )
            if dpg.does_item_exist(icon_tex_tag):
                pad = self.s(4.5)
                dpg.draw_image(icon_tex_tag, (pad, pad), (box_dim - pad, box_dim - pad))

    def _build_status_bar(self, suffix: str):
        """Builds the recessed telemetry status bar shared by Main and Settings views."""
        pill_tag = f"status_pill{suffix}"
        with dpg.child_window(
            tag=pill_tag,
            width=-1,
            height=self.s(36),
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            always_use_window_padding=True,
        ):
            with dpg.table(
                tag=f"status_table{suffix}",
                header_row=False,
                policy=dpg.mvTable_SizingStretchProp,
                borders_innerV=False,
                borders_outerV=False,
                borders_innerH=False,
                borders_outerH=False,
            ):
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(44))
                with dpg.table_row():
                    with dpg.group(horizontal=True, tag=f"status_pill{suffix}_row"):
                        with dpg.drawlist(width=self.s(16), height=self.s(20)):
                            dpg.draw_circle((self.s(8), self.s(11)), self.s(6.5), fill=(142, 145, 155, 65), color=(142, 145, 155, 65), tag=f"status_dot{suffix}_halo")
                            dpg.draw_circle((self.s(8), self.s(11)), self.s(4), fill=(142, 145, 155, 255), color=(142, 145, 155, 255), tag=f"status_dot{suffix}_inner")
                        with dpg.group(tag=f"status_txt_wrap{suffix}"):
                            dpg.add_spacer(height=self.s(2))
                            dpg.add_text("Ready • Default Mic Routing ON", tag=f"status_text{suffix}", color=[184, 186, 194])
                        dpg.bind_item_theme(f"status_txt_wrap{suffix}", self.theme_status_text_group)
                    dpg.bind_item_theme(f"status_pill{suffix}_row", self.theme_footer_row)

                    # Right 3-dash telemetry capsule badge
                    pw, ph = self.s(42), self.s(22)
                    with dpg.drawlist(width=pw, height=ph, tag=f"telemetry_pill{suffix}"):
                        dpg.draw_rectangle(
                            (0, 1),
                            (pw, ph - 1),
                            rounding=self.s(5),
                            fill=(26, 28, 34, 245),
                            color=(62, 66, 77, 200),
                        )
                        cy = ph / 2.0
                        bh = self.s(1.6)
                        dpg.draw_rectangle((self.s(6), cy - bh), (self.s(17), cy + bh), rounding=bh, fill=(116, 120, 132, 235), color=(116, 120, 132, 235))
                        dpg.draw_rectangle((self.s(20), cy - bh), (self.s(28), cy + bh), rounding=bh, fill=(134, 138, 150, 245), color=(134, 138, 150, 245))
                        dpg.draw_rectangle((self.s(31), cy - bh), (self.s(36), cy + bh), rounding=bh, fill=(150, 154, 166, 255), color=(150, 154, 166, 255))
        dpg.bind_item_theme(f"status_table{suffix}", self.theme_table_vflush)
        dpg.bind_item_theme(pill_tag, self.theme_status_pill)

    def _build_footer_bar(self, parent_suffix: str = ""):
        """Builds the attribution and social links footer matching existing logos."""
        row_tag = f"footer_sponsor_row{parent_suffix}"
        creator_tag = f"footer_creator_text{parent_suffix}"
        follow_tag = f"footer_follow_text{parent_suffix}"
        footer_bar_tag = f"footer_bar{parent_suffix}"

        with dpg.child_window(
            tag=footer_bar_tag,
            width=-1,
            height=self.s(44),
            border=False,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            always_use_window_padding=True,
        ):
            with dpg.table(
                header_row=False,
                policy=dpg.mvTable_SizingStretchProp,
                borders_innerV=False,
                borders_outerV=False,
                borders_innerH=False,
                borders_outerH=False,
            ):
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(214))
                with dpg.table_row():
                    with dpg.group(tag=f"footer_left_grp{parent_suffix}"):
                        dpg.add_spacer(height=self.s(4))
                        dpg.add_text("Created by loredounipass", color=[164, 168, 178], tag=creator_tag)
                    dpg.bind_item_theme(f"footer_left_grp{parent_suffix}", self.theme_status_text_group)

                    with dpg.group(horizontal=True, tag=row_tag):
                        with dpg.group(tag=f"footer_follow_wrap{parent_suffix}"):
                            dpg.add_spacer(height=self.s(4))
                            dpg.add_text("Follow Me", color=[164, 168, 178], tag=follow_tag)
                        dpg.bind_item_theme(f"footer_follow_wrap{parent_suffix}", self.theme_status_text_group)
                        btn_dim = self.s(22)

                        social_links = [
                            ("github", "icon_github", "https://github.com/loredounipass", "GitHub — click here"),
                            ("telegram", "icon_telegram", "https://t.me/deepnoisesupport", "Telegram Support — click here"),
                            ("tiktok", "icon_tiktok", "https://www.tiktok.com/@erickcedeno00", "TikTok — click here"),
                            ("instagram", "icon_instagram", "https://www.instagram.com/crypto_society00/?hl=en", "Instagram — click here"),
                        ]
                        for kind, tex, url, tip in social_links:
                            btag = f"footer_{kind}_btn{parent_suffix}"
                            if kind in self.social_textures:
                                dpg.add_image_button(
                                    tex,
                                    callback=_open_social_link(url),
                                    tag=btag,
                                    width=btn_dim,
                                    height=btn_dim,
                                )
                                dpg.bind_item_theme(btag, self.theme_icon_btn)
                                with dpg.tooltip(parent=btag):
                                    dpg.add_text(tip)
                            else:
                                dpg.add_button(
                                    label=kind.capitalize(),
                                    callback=_open_social_link(url),
                                    tag=btag,
                                    width=self.s(46),
                                    height=self.s(22),
                                )
                                dpg.bind_item_theme(btag, self.theme_icon_btn)

                    dpg.bind_item_theme(row_tag, self.theme_footer_row)

        dpg.bind_item_theme(footer_bar_tag, self.theme_footer_bar)
        if self.font_small:
            dpg.bind_item_font(creator_tag, self.font_small)
            dpg.bind_item_font(follow_tag, self.font_small)

    def _build_window_controls(self, suffix: str):
        """Builds the recessed window controls capsule [- □ ×] matching the header design."""
        pill_tag = f"win_ctrl_pill{suffix}"
        btn_dim = self.s(13)
        with dpg.child_window(
            tag=pill_tag,
            width=self.s(86),
            height=self.s(29),
            border=True,
            no_scrollbar=True,
            no_scroll_with_mouse=True,
            always_use_window_padding=True,
        ):
            with dpg.group(horizontal=True, tag=f"win_ctrl_grp{suffix}"):
                b_min = dpg.add_image_button(
                    "ui_icon_win_min",
                    callback=lambda: self.minimize_to_tray(),
                    tag=f"btn_win_min{suffix}",
                    width=btn_dim,
                    height=btn_dim,
                )
                dpg.bind_item_theme(b_min, self.theme_win_ctrl_btn)

                b_max = dpg.add_image_button(
                    "ui_icon_win_max",
                    callback=lambda: None,
                    tag=f"btn_win_max{suffix}",
                    width=btn_dim,
                    height=btn_dim,
                )
                dpg.bind_item_theme(b_max, self.theme_win_ctrl_btn)

                b_cls = dpg.add_image_button(
                    "ui_icon_win_close",
                    callback=lambda: self.minimize_to_tray(),
                    tag=f"btn_win_close{suffix}",
                    width=btn_dim,
                    height=btn_dim,
                )
                dpg.bind_item_theme(b_cls, self.theme_win_close_btn)
        dpg.bind_item_theme(pill_tag, self.theme_win_ctrl_pill)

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
            # Hidden state widgets referenced by audio_controller / tests
            dpg.add_text(
                self._get_idle_status(),
                tag="active_notice",
                color=self._get_idle_color(),
                show=False,
            )
            dpg.add_checkbox(
                label="Set as Default Microphone while active",
                default_value=self.config.get("auto_route", True),
                callback=self.on_auto_route_toggled,
                tag="chk_auto_route",
                show=False,
            )
            dpg.add_checkbox(
                label="Music & Singing Mode (Bypasses AI filter, 800ms sustain)",
                default_value=self.config.get("music_mode", False),
                callback=self.on_music_mode_toggled,
                tag="chk_music_mode",
                show=False,
            )
            dpg.add_checkbox(
                label="Launch automatically on Windows startup",
                default_value=self.is_autostart_active,
                callback=self.on_autostart_toggled,
                tag="chk_autostart",
                show=False,
            )
            dpg.add_slider_float(
                default_value=self._vad_value,
                min_value=self._vad_min,
                max_value=self._vad_max,
                format="%.2f",
                callback=self.on_vad_slider_changed,
                tag="slider_vad",
                show=False,
            )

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
                with dpg.child_window(
                    tag="main_view_panel",
                    pos=[1, 1],
                    width=panel_w,
                    height=panel_h,
                    border=False,
                    no_scrollbar=True,
                    no_scroll_with_mouse=True,
                    show=True,
                ):
                    # --- MAIN HEADER ---
                    with dpg.child_window(
                        tag="main_header_bar",
                        width=-1,
                        height=header_h,
                        border=False,
                        no_scrollbar=True,
                        no_scroll_with_mouse=True,
                        always_use_window_padding=True,
                    ):
                        with dpg.table(
                            header_row=False,
                            policy=dpg.mvTable_SizingStretchProp,
                            borders_innerV=False,
                            borders_outerV=False,
                            borders_innerH=False,
                            borders_outerH=False,
                        ):
                            dpg.add_table_column(init_width_or_weight=1.0)
                            dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(182))
                            with dpg.table_row():
                                with dpg.group(horizontal=True, tag="main_hdr_left"):
                                    if self.has_icon_texture:
                                        dpg.add_image("app_icon_texture", width=self.s(26), height=self.s(26))
                                    with dpg.group(tag="main_hdr_title_wrap"):
                                        dpg.add_spacer(height=self.s(3))
                                        dpg.add_text("DeepNoise - AI Noise Cancellation", tag="main_hdr_title", color=[245, 245, 247])
                                    dpg.bind_item_theme("main_hdr_title_wrap", self.theme_status_text_group)
                                dpg.bind_item_theme("main_hdr_left", self.theme_footer_row)

                                with dpg.group(horizontal=True, tag="main_hdr_right"):
                                    dpg.add_button(
                                        label="Settings",
                                        tag="btn_open_settings",
                                        callback=self.open_settings,
                                        width=self.s(82),
                                        height=self.s(29),
                                    )
                                    dpg.bind_item_theme("btn_open_settings", self.theme_header_settings_btn)
                                    if self.font_small:
                                        dpg.bind_item_font("btn_open_settings", self.font_small)

                                    self._build_window_controls("_main")
                                dpg.bind_item_theme("main_hdr_right", self.theme_footer_row)
                    dpg.bind_item_theme("main_header_bar", self.theme_header_bar)
                    if self.font_header:
                        dpg.bind_item_font("main_hdr_title", self.font_header)

                    dpg.add_separator()

                    # --- MAIN BODY ---
                    with dpg.child_window(
                        tag="main_body",
                        width=-1,
                        height=body_h,
                        border=False,
                        no_scrollbar=False,
                        no_scroll_with_mouse=False,
                        always_use_window_padding=True,
                    ):
                        # 1. Virtual Mic Readiness Banner
                        with dpg.child_window(
                            tag="status_card",
                            width=-1,
                            height=self.s(48),
                            border=True,
                            no_scrollbar=True,
                            no_scroll_with_mouse=True,
                            always_use_window_padding=True,
                        ):
                            with dpg.table(
                                header_row=False,
                                policy=dpg.mvTable_SizingStretchProp,
                                borders_innerV=False,
                                borders_outerV=False,
                                borders_innerH=False,
                                borders_outerH=False,
                            ):
                                dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(8))
                                dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(28))
                                dpg.add_table_column(init_width_or_weight=1.0)
                                dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(62 if self.is_vbcable_installed else 96))
                                with dpg.table_row():
                                    # Left glowing vertical accent bar
                                    with dpg.drawlist(width=self.s(6), height=self.s(28), tag="banner_accent_bar"):
                                        dpg.draw_rectangle(
                                            (0, self.s(2)),
                                            (self.s(3.5), self.s(26)),
                                            rounding=self.s(2),
                                            fill=(126, 226, 168, 220),
                                            color=(126, 226, 168, 220),
                                            tag="banner_accent_bar_rect",
                                        )

                                    badge_dim = self.s(26)
                                    with dpg.group(tag="banner_icon_wrap"):
                                        with dpg.drawlist(width=badge_dim, height=badge_dim, tag="banner_check_badge"):
                                            dpg.draw_circle((badge_dim / 2, badge_dim / 2), badge_dim / 2 - 1, fill=(21, 72, 46, 255), color=(54, 114, 80, 230))
                                            if dpg.does_item_exist("ui_icon_check_green"):
                                                pad = self.s(5)
                                                dpg.draw_image("ui_icon_check_green", (pad, pad), (badge_dim - pad, badge_dim - pad))
                                        with dpg.drawlist(width=badge_dim, height=badge_dim, tag="banner_warn_badge", show=False):
                                            dpg.draw_circle((badge_dim / 2, badge_dim / 2), badge_dim / 2 - 1, fill=(78, 52, 22, 255), color=(165, 108, 42, 230))
                                            if dpg.does_item_exist("ui_icon_warn_amber"):
                                                pad = self.s(5)
                                                dpg.draw_image("ui_icon_warn_amber", (pad, pad), (badge_dim - pad, badge_dim - pad))
                                    dpg.bind_item_theme("banner_icon_wrap", self.theme_status_text_group)

                                    with dpg.group(tag="status_text_group"):
                                        dpg.add_spacer(height=self.s(4))
                                        dpg.add_text("Virtual Mic: Ready for All Voice Apps & Games", tag="banner_text", color=[126, 226, 168])
                                    dpg.bind_item_theme("status_text_group", self.theme_status_text_group)

                                    with dpg.group(tag="status_btn_group"):
                                        with dpg.group(horizontal=True, tag="banner_eq_pill"):
                                            dpg.add_spacer(width=self.s(4))
                                            eq_w, eq_h = self.s(56), self.s(26)
                                            with dpg.drawlist(width=eq_w, height=eq_h, tag="banner_eq_dl"):
                                                dpg.draw_rectangle(
                                                    (0, 0),
                                                    (eq_w, eq_h),
                                                    rounding=self.s(6),
                                                    fill=(14, 21, 18, 225),
                                                    color=(54, 114, 80, 215),
                                                )
                                                base_heights = [self.s(6), self.s(12), self.s(8), self.s(14), self.s(10), self.s(6)]
                                                bar_w = self.s(3.2)
                                                gap = self.s(6.5)
                                                sx = self.s(10)
                                                by = eq_h - self.s(6)
                                                for idx, bh in enumerate(base_heights):
                                                    bx = sx + idx * gap
                                                    dpg.draw_rectangle(
                                                        (bx, by - bh),
                                                        (bx + bar_w, by),
                                                        rounding=self.s(1.6),
                                                        fill=(126, 226, 168, 235),
                                                        color=(126, 226, 168, 235),
                                                        tag=f"banner_eq_bar_{idx}",
                                                    )
                                        dpg.add_button(
                                            label="Install Driver",
                                            callback=self.show_install_modal,
                                            tag="banner_install_btn",
                                            width=-1,
                                            height=self.s(26),
                                            show=False,
                                        )
                                        dpg.add_button(
                                            label="How to Use",
                                            callback=self.show_how_to_use_modal,
                                            tag="banner_how_to_use_btn",
                                            width=-1,
                                            height=self.s(26),
                                            show=False,
                                        )
                                    dpg.bind_item_theme("status_btn_group", self.theme_status_text_group)
                        dpg.bind_item_theme("status_card", self.theme_status_card_ok)
                        dpg.bind_item_theme("banner_install_btn", self.theme_banner_btn)
                        dpg.bind_item_theme("banner_how_to_use_btn", self.theme_banner_btn)

                        dpg.add_spacer(height=self.s(10))

                        # 2. Microphone Input Selection Card
                        with dpg.child_window(
                            tag="mic_input_card",
                            width=-1,
                            height=self.s(94),
                            border=True,
                            no_scrollbar=True,
                            no_scroll_with_mouse=True,
                        ):
                            with dpg.child_window(
                                tag="mic_input_head",
                                width=-1,
                                height=self.s(36),
                                border=False,
                                no_scrollbar=True,
                                no_scroll_with_mouse=True,
                                always_use_window_padding=True,
                            ):
                                with dpg.table(
                                    tag="mic_hdr_table",
                                    header_row=False,
                                    policy=dpg.mvTable_SizingStretchProp,
                                    borders_innerV=False,
                                    borders_outerV=False,
                                    borders_innerH=False,
                                    borders_outerH=False,
                                ):
                                    dpg.add_table_column(init_width_or_weight=1.0)
                                    dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(16))
                                    with dpg.table_row():
                                        with dpg.group(horizontal=True, tag="mic_hdr_row"):
                                            self._add_card_icon_well("ui_icon_mic", "mic_hdr")
                                            with dpg.group(tag="mic_hdr_lbl_wrap"):
                                                dpg.add_spacer(height=self.s(2))
                                                dpg.add_text("Microphone Input:", tag="mic_input_lbl", color=[245, 245, 247])
                                            dpg.bind_item_theme("mic_hdr_lbl_wrap", self.theme_status_text_group)
                                        dpg.bind_item_theme("mic_hdr_row", self.theme_footer_row)

                                        with dpg.drawlist(width=self.s(14), height=self.s(20)):
                                            dpg.draw_circle((self.s(7), self.s(11)), self.s(5.5), fill=(0, 112, 224, 70), color=(0, 112, 224, 70))
                                            dpg.draw_circle((self.s(7), self.s(11)), self.s(3.0), fill=(0, 112, 224, 255), color=(10, 132, 255, 255))
                                dpg.bind_item_theme("mic_hdr_table", self.theme_table_vflush)
                            dpg.bind_item_theme("mic_input_head", self.theme_card_subhead)
                            if self.font_header:
                                dpg.bind_item_font("mic_input_lbl", self.font_header)

                            dpg.add_separator()

                            with dpg.child_window(
                                tag="mic_input_body",
                                width=-1,
                                height=self.s(56),
                                border=False,
                                no_scrollbar=True,
                                no_scroll_with_mouse=True,
                                always_use_window_padding=True,
                            ):
                                combo_items = list(self.device_map.keys())
                                dpg.add_combo(
                                    items=combo_items,
                                    default_value=self._get_selected_input_label(),
                                    callback=self.on_input_changed,
                                    tag="input_combo",
                                    no_arrow_button=True,
                                    width=-1,
                                )
                                dpg.bind_item_theme("input_combo", self.theme_combo_dark)
                            dpg.bind_item_theme("mic_input_body", self.theme_card_subbody)
                        dpg.bind_item_theme("mic_input_card", self.theme_card_split)

                        dpg.add_text("", tag="input_selection_hint", wrap=self.s(472), color=[255, 196, 107], show=False)

                        dpg.add_spacer(height=self.s(10))

                        # 3. Core Configuration Toggles Card
                        with dpg.child_window(
                            tag="toggles_card",
                            width=-1,
                            height=self.s(142),
                            border=True,
                            no_scrollbar=True,
                            no_scroll_with_mouse=True,
                        ):
                            self._add_card_toggle_row(
                                tag="chk_auto_route",
                                label="Set as Default Microphone while active",
                                initial_value=self.config.get("auto_route", True),
                                on_click=lambda: self._on_toggle_switch_clicked("chk_auto_route"),
                                icon_tex_tag="ui_icon_sliders",
                                wrap_width=self.s(338),
                                row_height=self.s(44),
                            )
                            dpg.add_separator()
                            self._add_card_toggle_row(
                                tag="chk_music_mode",
                                label="Music & Singing Mode (Bypasses AI filter, 800ms sustain)",
                                initial_value=self.config.get("music_mode", False),
                                on_click=lambda: self._on_toggle_switch_clicked("chk_music_mode"),
                                icon_tex_tag="ui_icon_music",
                                wrap_width=self.s(338),
                                row_height=self.s(52),
                            )
                            dpg.add_separator()
                            self._add_card_toggle_row(
                                tag="chk_autostart",
                                label="Launch automatically on Windows startup",
                                initial_value=self.is_autostart_active,
                                on_click=lambda: self._on_toggle_switch_clicked("chk_autostart"),
                                icon_tex_tag="ui_icon_power",
                                wrap_width=self.s(338),
                                row_height=self.s(44),
                            )
                        dpg.bind_item_theme("toggles_card", self.theme_card_split)

                        dpg.add_spacer(height=self.s(10))

                        # 4. Recessed Primary & Secondary Actions Dock
                        with dpg.child_window(
                            tag="actions_dock",
                            width=-1,
                            height=self.s(110),
                            border=True,
                            no_scrollbar=True,
                            no_scroll_with_mouse=True,
                            always_use_window_padding=True,
                        ):
                            dpg.add_button(
                                label="CANCEL NOISE",
                                callback=self.toggle_stream,
                                tag="btn_toggle",
                                width=-1,
                                height=self.s(41),
                            )
                            dpg.bind_item_theme("btn_toggle", self.theme_start_btn)

                            dpg.add_spacer(height=self.s(8))

                            dpg.add_button(
                                label="Hear Myself (11s Voice Test)",
                                callback=self.start_voice_test,
                                tag="btn_voice_test",
                                width=-1,
                                height=self.s(41),
                            )
                            dpg.bind_item_theme("btn_voice_test", self.theme_voice_btn)

                            dpg.add_spacer(height=self.s(6), tag="voice_test_spacer_toggle", show=False)

                            self._add_toggle_row(
                                tag="chk_voice_test_ai",
                                label="Apply Noise Canceling to Voice Test Recording",
                                initial_value=self.voice_test_ai_enabled,
                                on_click=lambda: self._on_toggle_switch_clicked("chk_voice_test_ai"),
                                show=False,
                            )
                        dpg.bind_item_theme("actions_dock", self.theme_actions_dock)

                        dpg.add_spacer(height=self.s(10))

                        # 5. Live Telemetry Status Line
                        self._build_status_bar("_main")

                    dpg.bind_item_theme("main_body", self.theme_body_area)

                    dpg.add_separator()

                    # --- MAIN FOOTER ---
                    self._build_footer_bar("")

                dpg.bind_item_theme("main_view_panel", self.theme_view_panel)

                # ============================================================
                # VIEW 2: SETTINGS VIEW PANEL
                # ============================================================
                with dpg.child_window(
                    tag="settings_view_panel",
                    pos=[panel_w + 1, 1],
                    width=panel_w,
                    height=panel_h,
                    border=False,
                    no_scrollbar=True,
                    no_scroll_with_mouse=True,
                    show=False,
                ):
                    # --- SETTINGS HEADER ---
                    with dpg.child_window(
                        tag="settings_header_bar",
                        width=-1,
                        height=header_h,
                        border=False,
                        no_scrollbar=True,
                        no_scroll_with_mouse=True,
                        always_use_window_padding=True,
                    ):
                        with dpg.table(
                            header_row=False,
                            policy=dpg.mvTable_SizingStretchProp,
                            borders_innerV=False,
                            borders_outerV=False,
                            borders_innerH=False,
                            borders_outerH=False,
                        ):
                            dpg.add_table_column(init_width_or_weight=1.0)
                            dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(92))
                            with dpg.table_row():
                                with dpg.group(horizontal=True, tag="settings_hdr_left"):
                                    b_back = dpg.add_image_button(
                                        "ui_icon_back",
                                        callback=self.close_settings,
                                        tag="btn_back_main",
                                        width=self.s(16),
                                        height=self.s(16),
                                    )
                                    dpg.bind_item_theme(b_back, self.theme_back_btn)
                                    if dpg.does_item_exist("ui_icon_tune_badge"):
                                        dpg.add_image("ui_icon_tune_badge", width=self.s(26), height=self.s(26))
                                    with dpg.group(tag="settings_hdr_title_wrap"):
                                        dpg.add_spacer(height=self.s(3))
                                        dpg.add_text("DeepNoise — Settings", tag="settings_hdr_title", color=[245, 245, 247])
                                    dpg.bind_item_theme("settings_hdr_title_wrap", self.theme_status_text_group)
                                dpg.bind_item_theme("settings_hdr_left", self.theme_footer_row)

                                with dpg.group(horizontal=True, tag="settings_hdr_right"):
                                    self._build_window_controls("_settings")
                                dpg.bind_item_theme("settings_hdr_right", self.theme_footer_row)
                    dpg.bind_item_theme("settings_header_bar", self.theme_header_bar)
                    if self.font_header:
                        dpg.bind_item_font("settings_hdr_title", self.font_header)

                    dpg.add_separator()

                    # --- SETTINGS BODY ---
                    with dpg.child_window(
                        tag="settings_body",
                        width=-1,
                        height=body_h,
                        border=False,
                        no_scrollbar=not needs_scroll,
                        no_scroll_with_mouse=not needs_scroll,
                        always_use_window_padding=True,
                    ):
                        # 1. Microphone Boost Split Card
                        with dpg.child_window(
                            tag="boost_card",
                            width=-1,
                            height=self.s(108),
                            border=True,
                            no_scrollbar=True,
                            no_scroll_with_mouse=True,
                        ):
                            with dpg.child_window(
                                tag="boost_head",
                                width=-1,
                                height=self.s(36),
                                border=False,
                                no_scrollbar=True,
                                no_scroll_with_mouse=True,
                                always_use_window_padding=True,
                            ):
                                with dpg.table(
                                    tag="boost_hdr_table",
                                    header_row=False,
                                    policy=dpg.mvTable_SizingStretchProp,
                                    borders_innerV=False,
                                    borders_outerV=False,
                                    borders_innerH=False,
                                    borders_outerH=False,
                                ):
                                    dpg.add_table_column(init_width_or_weight=1.0)
                                    dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(60))
                                    with dpg.table_row():
                                        with dpg.group(horizontal=True, tag="boost_hdr_left"):
                                            self._add_card_icon_well("ui_icon_boost", "boost_hdr")
                                            with dpg.group(tag="boost_lbl_wrap"):
                                                dpg.add_spacer(height=self.s(2))
                                                dpg.add_text("Microphone Boost:", tag="boost_title_lbl", color=[245, 245, 247])
                                            dpg.bind_item_theme("boost_lbl_wrap", self.theme_status_text_group)
                                        dpg.bind_item_theme("boost_hdr_left", self.theme_footer_row)

                                        boost_lbl = "0 dB" if self.mic_boost_db == 0 else f"+{self.mic_boost_db} dB"
                                        dpg.add_button(
                                            label=boost_lbl,
                                            tag="boost_readout",
                                            width=-1,
                                            height=self.s(23),
                                        )
                                        dpg.bind_item_theme("boost_readout", self.theme_badge_pill)
                                dpg.bind_item_theme("boost_hdr_table", self.theme_table_vflush)
                            dpg.bind_item_theme("boost_head", self.theme_card_subhead)

                            dpg.add_separator()

                            with dpg.child_window(
                                tag="boost_body",
                                width=-1,
                                height=self.s(68),
                                border=False,
                                no_scrollbar=True,
                                no_scroll_with_mouse=True,
                                always_use_window_padding=True,
                            ):
                                with dpg.child_window(
                                    tag="boost_tray",
                                    width=-1,
                                    height=self.s(42),
                                    border=True,
                                    no_scrollbar=True,
                                    no_scroll_with_mouse=True,
                                    always_use_window_padding=True,
                                ):
                                    with dpg.table(
                                        header_row=False,
                                        policy=dpg.mvTable_SizingStretchSame,
                                        borders_innerV=False,
                                        borders_outerV=False,
                                        borders_innerH=False,
                                        borders_outerH=False,
                                    ):
                                        for _ in range(4):
                                            dpg.add_table_column(init_width_or_weight=1.0)
                                        with dpg.table_row():
                                            dpg.add_button(label="0 dB", width=-1, height=self.s(32), tag="btn_boost_0", callback=lambda: self.set_mic_boost(0))
                                            dpg.add_button(label="+5 dB", width=-1, height=self.s(32), tag="btn_boost_5", callback=lambda: self.set_mic_boost(5))
                                            dpg.add_button(label="+10 dB", width=-1, height=self.s(32), tag="btn_boost_10", callback=lambda: self.set_mic_boost(10))
                                            dpg.add_button(label="+15 dB", width=-1, height=self.s(32), tag="btn_boost_15", callback=lambda: self.set_mic_boost(15))
                                dpg.bind_item_theme("boost_tray", self.theme_boost_tray)
                            dpg.bind_item_theme("boost_body", self.theme_card_subbody)
                        dpg.bind_item_theme("boost_card", self.theme_card_split)
                        if self.font_header:
                            dpg.bind_item_font("boost_title_lbl", self.font_header)
                        if self.font_mono:
                            dpg.bind_item_font("boost_readout", self.font_mono)
                            for b in (0, 5, 10, 15):
                                dpg.bind_item_font(f"btn_boost_{b}", self.font_mono)

                        dpg.add_spacer(height=self.s(14))

                        # 2. Voice Sensitivity Threshold Split Card
                        with dpg.child_window(
                            tag="threshold_card",
                            width=-1,
                            height=self.s(112),
                            border=True,
                            no_scrollbar=True,
                            no_scroll_with_mouse=True,
                        ):
                            with dpg.child_window(
                                tag="threshold_head",
                                width=-1,
                                height=self.s(36),
                                border=False,
                                no_scrollbar=True,
                                no_scroll_with_mouse=True,
                                always_use_window_padding=True,
                            ):
                                with dpg.table(
                                    tag="thresh_hdr_table",
                                    header_row=False,
                                    policy=dpg.mvTable_SizingStretchProp,
                                    borders_innerV=False,
                                    borders_outerV=False,
                                    borders_innerH=False,
                                    borders_outerH=False,
                                ):
                                    dpg.add_table_column(init_width_or_weight=1.0)
                                    dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(54))
                                    with dpg.table_row():
                                        with dpg.group(horizontal=True, tag="thresh_hdr_left"):
                                            self._add_card_icon_well("ui_icon_eq", "thresh_hdr")
                                            with dpg.group(tag="thresh_lbl_wrap"):
                                                dpg.add_spacer(height=self.s(2))
                                                dpg.add_text("Voice Sensitivity Threshold:", tag="thresh_title_lbl", color=[245, 245, 247])
                                            dpg.bind_item_theme("thresh_lbl_wrap", self.theme_status_text_group)
                                        dpg.bind_item_theme("thresh_hdr_left", self.theme_footer_row)

                                        dpg.add_button(
                                            label=f"{self._vad_value:.2f}",
                                            tag="threshold_readout",
                                            width=-1,
                                            height=self.s(23),
                                        )
                                        dpg.bind_item_theme("threshold_readout", self.theme_badge_pill)
                                dpg.bind_item_theme("thresh_hdr_table", self.theme_table_vflush)
                            dpg.bind_item_theme("threshold_head", self.theme_card_subhead)

                            dpg.add_separator()

                            with dpg.child_window(
                                tag="threshold_body",
                                width=-1,
                                height=self.s(74),
                                border=False,
                                no_scrollbar=True,
                                no_scroll_with_mouse=True,
                                always_use_window_padding=True,
                            ):
                                slider_w = panel_w - self.s(64)
                                slider_h = self.s(24)
                                self._vad_slider_w = slider_w
                                self._vad_slider_h = slider_h
                                with dpg.drawlist(width=slider_w, height=slider_h, tag="slider_vad_dl"):
                                    pass
                                self._draw_vad_slider()

                                with dpg.item_handler_registry(tag="slider_vad_handler"):
                                    dpg.add_item_clicked_handler(
                                        button=dpg.mvMouseButton_Left,
                                        callback=self._on_vad_drawlist_clicked,
                                    )
                                dpg.bind_item_handler_registry("slider_vad_dl", "slider_vad_handler")

                                with dpg.drawlist(width=slider_w, height=self.s(18), tag="vad_scale_dl"):
                                    pad_x = self.s(8)
                                    x0 = pad_x
                                    x1 = slider_w - pad_x
                                    mid_x = (x0 + x1) / 2.0
                                    fs = self.s(13)
                                    dpg.draw_text((x0, 0), "0.40", color=(168, 172, 182, 255), size=fs)
                                    dpg.draw_text((mid_x - self.s(13), 0), "0.65", color=(168, 172, 182, 255), size=fs)
                                    dpg.draw_text((x1 - self.s(26), 0), "0.90", color=(168, 172, 182, 255), size=fs)
                            dpg.bind_item_theme("threshold_body", self.theme_card_subbody)
                        dpg.bind_item_theme("threshold_card", self.theme_card_split)
                        if self.font_header:
                            dpg.bind_item_font("thresh_title_lbl", self.font_header)
                        if self.font_mono:
                            dpg.bind_item_font("threshold_readout", self.font_mono)

                        dpg.add_spacer(height=self.s(14))

                        # 3. How to Use Split Card (Option 1: 1 step at a time + Next button)
                        with dpg.child_window(
                            tag="how_to_use_card",
                            width=-1,
                            height=self.s(164),
                            border=True,
                            no_scrollbar=True,
                            no_scroll_with_mouse=True,
                        ):
                            with dpg.child_window(
                                tag="how_to_use_head",
                                width=-1,
                                height=self.s(36),
                                border=False,
                                no_scrollbar=True,
                                no_scroll_with_mouse=True,
                                always_use_window_padding=True,
                            ):
                                with dpg.table(
                                    tag="htu_hdr_table",
                                    header_row=False,
                                    policy=dpg.mvTable_SizingStretchProp,
                                    borders_innerV=False,
                                    borders_outerV=False,
                                    borders_innerH=False,
                                    borders_outerH=False,
                                ):
                                    dpg.add_table_column(init_width_or_weight=1.0)
                                    dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(36))
                                    with dpg.table_row():
                                        with dpg.group(horizontal=True, tag="htu_hdr_left"):
                                            self._add_card_icon_well("ui_icon_help", "htu_hdr")
                                            with dpg.group(tag="htu_lbl_wrap"):
                                                dpg.add_spacer(height=self.s(2))
                                                dpg.add_text("How to Use", tag="htu_title_lbl", color=[245, 245, 247])
                                            dpg.bind_item_theme("htu_lbl_wrap", self.theme_status_text_group)
                                        dpg.bind_item_theme("htu_hdr_left", self.theme_footer_row)

                                        with dpg.group(tag="htu_cnt_wrap"):
                                            dpg.add_spacer(height=self.s(3))
                                            dpg.add_text("1 / 3", tag="how_to_use_counter", color=[142, 145, 155])
                                        dpg.bind_item_theme("htu_cnt_wrap", self.theme_status_text_group)
                                dpg.bind_item_theme("htu_hdr_table", self.theme_table_vflush)
                            dpg.bind_item_theme("how_to_use_head", self.theme_card_subhead)
                            if self.font_header:
                                dpg.bind_item_font("htu_title_lbl", self.font_header)
                            if self.font_small:
                                dpg.bind_item_font("how_to_use_counter", self.font_small)

                            dpg.add_separator()

                            with dpg.child_window(
                                tag="how_to_use_step_body",
                                width=-1,
                                height=self.s(80),
                                border=False,
                                no_scrollbar=True,
                                no_scroll_with_mouse=True,
                                always_use_window_padding=True,
                            ):
                                first_icon, first_text = HOW_TO_USE_STEPS[0]
                                with dpg.table(
                                    header_row=False,
                                    policy=dpg.mvTable_SizingStretchProp,
                                    borders_innerV=False,
                                    borders_outerV=False,
                                    borders_innerH=False,
                                    borders_outerH=False,
                                ):
                                    dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(38))
                                    dpg.add_table_column(init_width_or_weight=1.0)
                                    with dpg.table_row():
                                        box_dim = self.s(28)
                                        with dpg.drawlist(width=box_dim, height=box_dim, tag="htu_step_icon_well"):
                                            dpg.draw_rectangle(
                                                (0, 0),
                                                (box_dim, box_dim),
                                                rounding=self.s(6),
                                                fill=(42, 45, 53, 245),
                                                color=(68, 72, 84, 215),
                                            )
                                            if dpg.does_item_exist(first_icon):
                                                pad = self.s(6)
                                                dpg.draw_image(
                                                    first_icon,
                                                    (pad, pad),
                                                    (box_dim - pad, box_dim - pad),
                                                    tag="how_to_use_step_icon_img",
                                                )

                                        dpg.add_text(
                                            first_text,
                                            tag="how_to_use_step_text",
                                            color=[196, 200, 210],
                                            wrap=self.s(388),
                                        )
                            dpg.bind_item_theme("how_to_use_step_body", self.theme_card_subbody)
                            if self.font_notice:
                                dpg.bind_item_font("how_to_use_step_text", self.font_notice)

                            dpg.add_separator()

                            with dpg.child_window(
                                tag="how_to_use_step_footer",
                                width=-1,
                                height=self.s(44),
                                border=False,
                                no_scrollbar=True,
                                no_scroll_with_mouse=True,
                                always_use_window_padding=True,
                            ):
                                with dpg.table(
                                    header_row=False,
                                    policy=dpg.mvTable_SizingStretchProp,
                                    borders_innerV=False,
                                    borders_outerV=False,
                                    borders_innerH=False,
                                    borders_outerH=False,
                                ):
                                    dpg.add_table_column(init_width_or_weight=1.0)
                                    dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(84))
                                    with dpg.table_row():
                                        with dpg.group(tag="htu_dots_wrap"):
                                            dpg.add_spacer(height=self.s(8))
                                            with dpg.drawlist(width=self.s(80), height=self.s(12), tag="how_to_use_dots_dl"):
                                                pass
                                        dpg.bind_item_theme("htu_dots_wrap", self.theme_status_text_group)

                                        dpg.add_button(
                                            label="Next",
                                            tag="btn_how_to_use_next",
                                            callback=self._next_how_to_use_step,
                                            width=-1,
                                            height=self.s(26),
                                        )
                                        dpg.bind_item_theme("btn_how_to_use_next", self.theme_next_btn)
                                        if self.font_small:
                                            dpg.bind_item_font("btn_how_to_use_next", self.font_small)
                            dpg.bind_item_theme("how_to_use_step_footer", self.theme_step_body)
                            self._draw_how_to_use_dots()

                        dpg.bind_item_theme("how_to_use_card", self.theme_card_split)

                        dpg.add_spacer(height=self.s(14))

                        # 4. Settings Status Line (parity with Main)
                        self._build_status_bar("_settings")

                    dpg.bind_item_theme("settings_body", self.theme_body_area)

                    dpg.add_separator()

                    # --- SETTINGS FOOTER ---
                    self._build_footer_bar("_settings")

                dpg.bind_item_theme("settings_view_panel", self.theme_view_panel)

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

        # Viewport overlay draw layer: top optical rim, button icons, combo accent/chevron, CANCEL LED
        with dpg.viewport_drawlist(front=True, tag="viewport_overlay_layer"):
            dpg.draw_line(
                (self.s(26), self.s(4)),
                (vp_w - self.s(26), self.s(4)),
                color=(245, 245, 247, 70),
                thickness=1,
                tag="ov_top_specular",
            )
            dpg.draw_rectangle(
                [0, 0],
                [1, 1],
                rounding=self.s(2),
                fill=(0, 112, 224, 255),
                color=(10, 132, 255, 255),
                tag="ov_combo_accent",
                show=False,
            )
            dpg.draw_circle(
                [0, 0],
                self.s(4.5),
                fill=(255, 255, 255, 65),
                color=(255, 255, 255, 65),
                tag="ov_cancel_led_halo",
                show=False,
            )
            dpg.draw_circle(
                [0, 0],
                self.s(2.5),
                fill=(225, 250, 236, 245),
                color=(225, 250, 236, 245),
                tag="ov_cancel_led",
                show=False,
            )
            for draw_tag, tex_tag in [
                ("ov_icon_settings", "ui_icon_settings"),
                ("ov_icon_toggle", "ui_icon_mic_white"),
                ("ov_icon_voice_test", "ui_icon_headphones_white"),
                ("ov_icon_next", "ui_icon_chevron_right"),
                ("ov_icon_unfold", "ui_icon_unfold_more"),
            ]:
                if dpg.does_item_exist(tex_tag):
                    dpg.draw_image(tex_tag, [0, 0], [1, 1], tag=draw_tag, show=False)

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

    def _next_how_to_use_step(self, sender=None, app_data=None):
        """Advances How to Use card to the next step (Option 1 -> 2 -> 3 -> 1)."""
        self._how_to_use_step = (getattr(self, "_how_to_use_step", 0) + 1) % len(HOW_TO_USE_STEPS)
        icon_tex, step_text = HOW_TO_USE_STEPS[self._how_to_use_step]
        if dpg.does_item_exist("how_to_use_counter"):
            dpg.set_value("how_to_use_counter", f"{self._how_to_use_step + 1} / {len(HOW_TO_USE_STEPS)}")
        if dpg.does_item_exist("how_to_use_step_text"):
            dpg.set_value("how_to_use_step_text", step_text)
        if dpg.does_item_exist("how_to_use_step_icon_img") and dpg.does_item_exist(icon_tex):
            dpg.configure_item("how_to_use_step_icon_img", texture_tag=icon_tex)
        self._draw_how_to_use_dots()

    def _draw_how_to_use_dots(self):
        """Draws the 3 step progress indicators inside How to Use."""
        if not dpg.does_item_exist("how_to_use_dots_dl"):
            return
        dpg.delete_item("how_to_use_dots_dl", children_only=True)
        active_idx = getattr(self, "_how_to_use_step", 0)
        x = self.s(2)
        cy = self.s(6)
        for idx in range(len(HOW_TO_USE_STEPS)):
            if idx == active_idx:
                pw = self.s(18)
                dpg.draw_rectangle(
                    (x, cy - self.s(3)),
                    (x + pw, cy + self.s(3)),
                    rounding=self.s(3),
                    fill=(0, 112, 224, 255),
                    color=(0, 112, 224, 255),
                    parent="how_to_use_dots_dl",
                )
                x += pw + self.s(6)
            else:
                r = self.s(3)
                dpg.draw_circle(
                    (x + r, cy),
                    r,
                    fill=(67, 71, 82, 255),
                    color=(67, 71, 82, 255),
                    parent="how_to_use_dots_dl",
                )
                x += r * 2 + self.s(6)

    def _draw_vad_slider(self):
        """Draws the custom continuous Voice Sensitivity Threshold slider track, fill, and thumb."""
        if not dpg.does_item_exist("slider_vad_dl"):
            return
        dpg.delete_item("slider_vad_dl", children_only=True)
        w = getattr(self, "_vad_slider_w", self.s(450))
        h = getattr(self, "_vad_slider_h", self.s(24))
        pad_x = self.s(8)
        x0 = pad_x
        x1 = max(x0 + 10, w - pad_x)
        cy = h / 2.0
        track_half = self.s(3)

        val = getattr(self, "_vad_value", 0.70)
        t = max(0.0, min(1.0, (val - self._vad_min) / (self._vad_max - self._vad_min)))
        thumb_x = x0 + t * (x1 - x0)

        # Recessed track
        dpg.draw_rectangle(
            (x0, cy - track_half),
            (x1, cy + track_half),
            rounding=track_half,
            fill=(14, 15, 19, 255),
            color=(67, 71, 82, 220),
            parent="slider_vad_dl",
        )
        # Filled blue portion
        if thumb_x > x0 + 1:
            dpg.draw_rectangle(
                (x0, cy - track_half),
                (max(x0 + track_half * 2, thumb_x), cy + track_half),
                rounding=track_half,
                fill=(0, 112, 224, 255),
                color=(0, 112, 224, 255),
                parent="slider_vad_dl",
            )
        # Circular thumb (blue ring + bright center)
        dpg.draw_circle(
            (thumb_x, cy),
            self.s(8),
            fill=(0, 112, 224, 255),
            color=(0, 112, 224, 255),
            parent="slider_vad_dl",
        )
        dpg.draw_circle(
            (thumb_x, cy),
            self.s(5.5),
            fill=(245, 245, 247, 255),
            color=(245, 245, 247, 255),
            parent="slider_vad_dl",
        )

    def _update_vad_from_mouse(self):
        """Updates VAD slider value from current mouse X coordinate."""
        if not dpg.does_item_exist("slider_vad_dl"):
            return
        try:
            mx = dpg.get_mouse_pos(local=False)[0]
            rect_min_x = dpg.get_item_rect_min("slider_vad_dl")[0]
            w = getattr(self, "_vad_slider_w", self.s(450))
            pad_x = self.s(8)
            x0 = pad_x
            x1 = max(x0 + 10, w - pad_x)
            local_x = mx - rect_min_x
            t = max(0.0, min(1.0, (local_x - x0) / (x1 - x0)))
            new_val = round(self._vad_min + t * (self._vad_max - self._vad_min), 2)
            if abs(new_val - self._vad_value) >= 0.005:
                self._vad_value = new_val
                self._draw_vad_slider()
                if dpg.does_item_exist("threshold_readout"):
                    dpg.configure_item("threshold_readout", label=f"{new_val:.2f}")
                if dpg.does_item_exist("slider_vad"):
                    dpg.set_value("slider_vad", new_val)
                self.on_vad_slider_changed("slider_vad", new_val)
        except Exception:
            pass

    def _on_vad_drawlist_clicked(self, sender=None, app_data=None):
        """Starts dragging the custom VAD threshold slider."""
        self._vad_dragging = True
        self._update_vad_from_mouse()

    def _sync_banner_eq_animation(self):
        """Animates the 6 vertical EQ bars in the Virtual Mic banner (~15fps smooth breathe)."""
        if not dpg.does_item_exist("banner_eq_pill") or not dpg.is_item_visible("banner_eq_pill"):
            return
        now = time.perf_counter()
        if now - getattr(self, "_eq_last_step", 0.0) < 0.065:
            return
        self._eq_last_step = now

        eq_h = self.s(26)
        bar_w = self.s(3.2)
        gap = self.s(6.5)
        sx = self.s(10)
        by = eq_h - self.s(6)
        max_heights = [self.s(6), self.s(12), self.s(8), self.s(14), self.s(10), self.s(6)]
        delays = [0.0, 0.3, 0.6, 0.15, 0.45, 0.75]

        for idx, (mh, dly) in enumerate(zip(max_heights, delays)):
            btag = f"banner_eq_bar_{idx}"
            if not dpg.does_item_exist(btag):
                continue
            phase = 0.5 + 0.5 * math.sin((now + dly) * (2.0 * math.pi / 2.2))
            bh = mh * (0.55 + 0.45 * phase)
            alpha = int(190 + 65 * phase)
            bx = sx + idx * gap
            dpg.configure_item(
                btag,
                pmin=(bx, by - bh),
                pmax=(bx + bar_w, by),
                fill=(126, 226, 168, alpha),
                color=(126, 226, 168, alpha),
            )

    def _sync_button_icon_overlays(self):
        """Positions crisp overlay icons, combo accent bar/chevron, and CANCEL LED clipped to stage."""
        if not dpg.does_item_exist("viewport_overlay_layer"):
            return
        modal_open = dpg.does_item_exist("modal_vbcable") and dpg.is_item_shown("modal_vbcable")
        if modal_open:
            dpg.configure_item("viewport_overlay_layer", show=False)
            return
        dpg.configure_item("viewport_overlay_layer", show=True)

        vp_w = max(1, dpg.get_viewport_client_width())
        clip_l = float(self.s(5))
        clip_r = float(vp_w - self.s(5))

        # 1. Button icon overlays
        specs = [
            ("btn_open_settings", "ov_icon_settings", self.s(14), 0.72, "left", self.font_small, self.s(5)),
            ("btn_toggle", "ov_icon_toggle", self.s(17), 0.535, "left", self.font_btn, self.s(11)),
            ("btn_voice_test", "ov_icon_voice_test", self.s(17), 0.535, "left", self.font_btn, self.s(11)),
            ("btn_how_to_use_next", "ov_icon_next", self.s(13), 0.34, "right", self.font_small, self.s(5)),
        ]
        for btn_tag, ov_tag, icon_sz, align_x, side, font_used, gap in specs:
            if not dpg.does_item_exist(ov_tag):
                continue
            if not dpg.does_item_exist(btn_tag) or not dpg.is_item_visible(btn_tag):
                dpg.configure_item(ov_tag, show=False)
                continue
            cfg = dpg.get_item_configuration(btn_tag)
            if btn_tag == "btn_voice_test" and isinstance(cfg, dict) and not cfg.get("enabled", True):
                dpg.configure_item(ov_tag, show=False)
                continue

            bmin = dpg.get_item_rect_min(btn_tag)
            bsize = dpg.get_item_rect_size(btn_tag)
            if not bmin or not bsize or bsize[0] <= 2 or bsize[1] <= 2:
                dpg.configure_item(ov_tag, show=False)
                continue
            if bmin[0] + bsize[0] <= clip_l or bmin[0] >= clip_r:
                dpg.configure_item(ov_tag, show=False)
                continue

            label = str(dpg.get_item_label(btn_tag) or "")
            tsize = dpg.get_text_size(label, font=font_used) if font_used else dpg.get_text_size(label)
            tw = float(tsize[0]) if tsize else float(len(label) * self.s(7))
            text_x = bmin[0] + max(0.0, (bsize[0] - tw) * align_x)

            ix0 = (text_x - gap - icon_sz) if side == "left" else (text_x + tw + gap)
            iy0 = bmin[1] + (bsize[1] - icon_sz) * 0.5
            ix1 = ix0 + icon_sz
            iy1 = iy0 + icon_sz

            if ix1 <= clip_l or ix0 >= clip_r:
                dpg.configure_item(ov_tag, show=False)
                continue

            c_x0 = max(clip_l, ix0)
            c_x1 = min(clip_r, ix1)
            u0 = (c_x0 - ix0) / float(icon_sz)
            u1 = (c_x1 - ix0) / float(icon_sz)
            dpg.configure_item(ov_tag, pmin=[c_x0, iy0], pmax=[c_x1, iy1], uv_min=[u0, 0.0], uv_max=[u1, 1.0], show=True)

        # 2. CANCEL NOISE right-side status LED dot
        if dpg.does_item_exist("btn_toggle") and dpg.is_item_visible("btn_toggle"):
            bmin = dpg.get_item_rect_min("btn_toggle")
            bsize = dpg.get_item_rect_size("btn_toggle")
            if bmin and bsize and bsize[0] > 20:
                cx = bmin[0] + bsize[0] - self.s(15)
                cy = bmin[1] + bsize[1] * 0.5
                if clip_l + 4 < cx < clip_r - 4:
                    dpg.configure_item("ov_cancel_led_halo", center=[cx, cy], show=True)
                    dpg.configure_item("ov_cancel_led", center=[cx, cy], show=True)
                else:
                    dpg.configure_item("ov_cancel_led_halo", show=False)
                    dpg.configure_item("ov_cancel_led", show=False)
            else:
                dpg.configure_item("ov_cancel_led_halo", show=False)
                dpg.configure_item("ov_cancel_led", show=False)
        else:
            dpg.configure_item("ov_cancel_led_halo", show=False)
            dpg.configure_item("ov_cancel_led", show=False)

        # 3. Microphone Input combo left vertical blue bar & right double chevron
        if dpg.does_item_exist("input_combo") and dpg.is_item_visible("input_combo"):
            cmin = dpg.get_item_rect_min("input_combo")
            csize = dpg.get_item_rect_size("input_combo")
            if cmin and csize and csize[0] > 30:
                bar_x0 = cmin[0] + self.s(10)
                bar_x1 = bar_x0 + self.s(3.2)
                bar_y0 = cmin[1] + self.s(7)
                bar_y1 = cmin[1] + csize[1] - self.s(7)
                if bar_x1 > clip_l and bar_x0 < clip_r:
                    dpg.configure_item(
                        "ov_combo_accent",
                        pmin=[max(clip_l, bar_x0), bar_y0],
                        pmax=[min(clip_r, bar_x1), bar_y1],
                        show=True,
                    )
                else:
                    dpg.configure_item("ov_combo_accent", show=False)

                if dpg.does_item_exist("ov_icon_unfold"):
                    usz = self.s(15)
                    ux0 = cmin[0] + csize[0] - usz - self.s(10)
                    uy0 = cmin[1] + (csize[1] - usz) * 0.5
                    ux1 = ux0 + usz
                    uy1 = uy0 + usz
                    if ux1 > clip_l and ux0 < clip_r:
                        cx0 = max(clip_l, ux0)
                        cx1 = min(clip_r, ux1)
                        dpg.configure_item(
                            "ov_icon_unfold",
                            pmin=[cx0, uy0],
                            pmax=[cx1, uy1],
                            uv_min=[(cx0 - ux0) / float(usz), 0.0],
                            uv_max=[(cx1 - ux0) / float(usz), 1.0],
                            show=True,
                        )
                    else:
                        dpg.configure_item("ov_icon_unfold", show=False)
            else:
                dpg.configure_item("ov_combo_accent", show=False)
                if dpg.does_item_exist("ov_icon_unfold"):
                    dpg.configure_item("ov_icon_unfold", show=False)
        else:
            dpg.configure_item("ov_combo_accent", show=False)
            if dpg.does_item_exist("ov_icon_unfold"):
                dpg.configure_item("ov_icon_unfold", show=False)

    def _on_render_frame(self):
        """Per-frame UI updates: slide animation, EQ animation, slider dragging, overlays."""
        if not getattr(self, "_ui_built", False):
            return

        # 1. Step slide transition if active
        anim = getattr(self, "_slide_anim", None)
        if anim is not None:
            w = getattr(self, "_panel_w", self.s(514))
            p = min(1.0, (time.perf_counter() - anim["start"]) / anim["duration"])
            ease = 1.0 - (1.0 - p) ** 3
            main_x = int(round(anim["from_x"] + (anim["to_x"] - anim["from_x"]) * ease))
            if dpg.does_item_exist("main_view_panel"):
                dpg.set_item_pos("main_view_panel", [main_x, 1])
            if dpg.does_item_exist("settings_view_panel"):
                dpg.set_item_pos("settings_view_panel", [main_x + w, 1])
            if p >= 1.0:
                self._slide_anim = None
                if self._active_view == "settings":
                    dpg.hide_item("main_view_panel")
                    dpg.set_item_pos("settings_view_panel", [1, 1])
                else:
                    dpg.hide_item("settings_view_panel")
                    dpg.set_item_pos("main_view_panel", [1, 1])

        # 2. Handle active VAD slider drag
        if getattr(self, "_vad_dragging", False):
            if dpg.is_mouse_button_down(dpg.mvMouseButton_Left):
                self._update_vad_from_mouse()
            else:
                self._vad_dragging = False

        # 3. Animate Virtual Mic EQ badge bars
        self._sync_banner_eq_animation()

        # 4. Sync visible status displays from active_notice
        self._sync_status_displays()

        # 5. Sync icon overlays, combo indicators, and CANCEL LED
        self._sync_button_icon_overlays()

    def _compute_initial_viewport_size(self):
        """Computes clamped viewport dimensions matching both Main and Settings views."""
        _, _, work_w, work_h = self._get_work_area()
        margin_x = self.s(16)
        margin_y = self.s(12)
        desired_w = self.s(524)
        desired_h = self.s(602)
        max_w = max(self.s(380), work_w - margin_x * 2)
        max_h = max(self.s(400), work_h - margin_y * 2)
        return min(desired_w, max_w), min(desired_h, max_h)

    def _pre_check_screen_fit(self):
        """Pre-check whether the desired viewport height fits the active monitor work area."""
        _, _, _, work_h = self._get_work_area()
        margin_y = self.s(12)
        desired_h = self.s(602)
        max_h = max(self.s(400), work_h - margin_y * 2)
        self._viewport_needs_scroll = (desired_h > max_h)
        if self._viewport_needs_scroll:
            print(
                f"[GUI] Small screen detected: work area height {work_h}px, "
                f"desired {desired_h}px — scrollbar will be enabled"
            )

    def _get_work_area(self):
        """Queries the active monitor work area (excludes taskbar). Returns (x, y, w, h)."""
        try:
            class MONITORINFO(ctypes.Structure):
                _fields_ = [
                    ("cbSize", wintypes.DWORD),
                    ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT),
                    ("dwFlags", wintypes.DWORD),
                ]
            cursor_pos = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(cursor_pos))
            MONITOR_DEFAULTTONEAREST = 2
            hmon = user32.MonitorFromPoint(cursor_pos, MONITOR_DEFAULTTONEAREST)
            mi = MONITORINFO()
            mi.cbSize = ctypes.sizeof(MONITORINFO)
            if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                return (
                    mi.rcWork.left,
                    mi.rcWork.top,
                    mi.rcWork.right - mi.rcWork.left,
                    mi.rcWork.bottom - mi.rcWork.top,
                )
        except Exception:
            pass
        try:
            work_rect = wintypes.RECT()
            user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(work_rect), 0)
            return (
                work_rect.left,
                work_rect.top,
                work_rect.right - work_rect.left,
                work_rect.bottom - work_rect.top,
            )
        except Exception:
            pass
        try:
            sw = user32.GetSystemMetrics(0) or 1920
            sh = user32.GetSystemMetrics(1) or 1080
            return (0, 0, sw, sh)
        except Exception:
            return (0, 0, 1920, 1080)

    def _setup_viewport(self):
        """Creates and positions the borderless dark DearPyGui viewport in the work area."""
        work_x, work_y, work_w, work_h = self._get_work_area()
        margin_x = self.s(16)
        margin_y = self.s(12)

        desired_w = self.s(524)
        desired_h = self.s(602)
        vp_w, vp_h = self._compute_initial_viewport_size()

        self._viewport_needs_scroll = (vp_h < desired_h)
        self._work_area = (work_x, work_y, work_w, work_h)

        if self._viewport_needs_scroll:
            print(f"[GUI] Screen constrained: viewport {vp_w}x{vp_h} (desired {desired_w}x{desired_h}), scroll enabled")

        x_pos = max(work_x, work_x + work_w - vp_w - margin_x)
        y_pos = max(work_y, work_y + work_h - vp_h - margin_y)

        dpg.create_viewport(
            title="DeepNoise - AI Noise Cancellation",
            small_icon=ICON_ICO_PATH if os.path.exists(ICON_ICO_PATH) else "",
            large_icon=ICON_ICO_PATH if os.path.exists(ICON_ICO_PATH) else "",
            width=vp_w,
            height=vp_h,
            x_pos=x_pos,
            y_pos=y_pos,
            resizable=False,
            decorated=False,
            clear_color=(24, 26, 32, 255),
        )
        dpg.setup_dearpygui()
        dpg.show_viewport()
        dpg.set_primary_window("main_window", True)

        # Render 3 layout frames to settle font glyphs & overlay coordinates
        for _ in range(3):
            self._on_render_frame()
            dpg.render_dearpygui_frame()

        # Position at bottom-right of work area & apply dark DWM + rounded corners
        try:
            hwnd = user32.FindWindowW(None, "DeepNoise - AI Noise Cancellation")
            if hwnd:
                apply_dwm_title_bar(hwnd)
                rect = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                win_w = rect.right - rect.left
                win_h = rect.bottom - rect.top

                if win_h > work_h - margin_y:
                    win_h = work_h - margin_y
                    user32.SetWindowPos(hwnd, 0, 0, 0, win_w, win_h, 0x0002 | 0x0004)
                    dpg.set_viewport_height(win_h)
                    self._viewport_needs_scroll = True
                    for body_tag in ("main_body", "settings_body"):
                        if dpg.does_item_exist(body_tag):
                            dpg.configure_item(body_tag, no_scrollbar=False, no_scroll_with_mouse=False)

                class MONITORINFO(ctypes.Structure):
                    _fields_ = [
                        ("cbSize", wintypes.DWORD),
                        ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD),
                    ]
                hmon = user32.MonitorFromWindow(hwnd, 2)
                mi = MONITORINFO()
                mi.cbSize = ctypes.sizeof(MONITORINFO)
                if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    user32.GetWindowRect(hwnd, ctypes.byref(rect))
                    win_w = rect.right - rect.left
                    win_h = rect.bottom - rect.top
                    target_x = max(mi.rcWork.left, mi.rcWork.right - win_w - margin_x)
                    target_y = max(mi.rcWork.top, mi.rcWork.bottom - win_h - margin_y)
                    user32.SetWindowPos(hwnd, 0, target_x, target_y, 0, 0, 0x0001 | 0x0004)
                    self._fixed_x = target_x
                    self._fixed_y = target_y
                    self._fixed_w = win_w
                    self._fixed_h = win_h
                    self._lock_window_pos = True
                    apply_rounded_window_region(hwnd, win_w, win_h, self.s(10))
        except Exception as e:
            print(f"[WARN] Failed to position window: {e}")

        self._update_cable_banner()
        self._update_selection_hint()
        self._on_render_frame()
        dpg.render_dearpygui_frame()

        if not self.is_vbcable_installed:
            dpg.show_item("modal_vbcable")

        self._start_tray_icon()
        threading.Thread(target=self._setup_window_hook, daemon=True).start()
