"""
DeepNoise UI Main Layout and Viewport Configuration.
Assembles the main application window, controls, headers, social links,
and configures the taskbar-aware viewport placement.
"""
import os
import sys
import ctypes
from ctypes import wintypes
import threading
import webbrowser
from PIL import Image

import dearpygui.dearpygui as dpg

from .assets import (
    APP_DIR,
    ICON_PNG_PATH,
    ICON_ICO_PATH,
    _image_to_dpg_texture,
    prepare_social_icon,
)
from .win32_window import apply_dwm_title_bar, user32


class UILayoutMixin:
    """Mixin for main UI layout structure, textures, and viewport initialization."""

    def _load_textures(self):
        """Loads static textures for application icon and social footer buttons."""
        self.has_icon_texture = False
        if os.path.exists(ICON_PNG_PATH):
            try:
                iw, ih, ic, idata = dpg.load_image(ICON_PNG_PATH)
                with dpg.texture_registry(show=False):
                    dpg.add_static_texture(width=iw, height=ih, default_value=idata, tag="app_icon_texture")
                self.has_icon_texture = True
            except Exception as e:
                print(f"[WARN] Failed to load icon texture: {e}")

        # Social icon textures (from root assets)
        self.social_textures = {}
        icon_dim = self.s(22)
        social_assets = {
            "github": ("icon_github", os.path.join(APP_DIR, "github.jfif")),
            "telegram": ("icon_telegram", os.path.join(APP_DIR, "telegram.jpg")),
            "tiktok": ("icon_tiktok", os.path.join(APP_DIR, "tiktok.avif")),
            "instagram": ("icon_instagram", os.path.join(APP_DIR, "instagram.webp")),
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

    def _build_main_layout(self):
        """Constructs the primary DeepNoise application window and its controls."""
        # Enable vertical scrollbar only when content overflows the available
        # screen height (e.g. small laptops at high DPI scaling).
        needs_scroll = getattr(self, "_viewport_needs_scroll", False)
        with dpg.window(
            tag="main_window",
            no_title_bar=True,
            no_resize=True,
            no_move=True,
            no_scrollbar=not needs_scroll,
            no_scroll_with_mouse=not needs_scroll,
        ):
            # --- HEADER ---
            dpg.add_spacer(height=self.s(2))

            # --- VB-CABLE STATUS CARD ---
            with dpg.child_window(tag="status_card", width=-1, height=self.s(44), border=True, no_scrollbar=True):
                with dpg.table(header_row=False, policy=dpg.mvTable_SizingStretchProp):
                    dpg.add_table_column(init_width_or_weight=1.0)
                    dpg.add_table_column(width_fixed=True, init_width_or_weight=self.s(120))
                    with dpg.table_row():
                        with dpg.group(tag="status_text_group"):
                            dpg.add_spacer(height=self.s(3))
                            dpg.add_text(
                                "Virtual Mic Status",
                                tag="banner_text",
                                color=[18, 140, 68]
                            )
                        with dpg.group(tag="status_btn_group"):
                            dpg.add_button(
                                label="Install Driver",
                                callback=self.show_install_modal,
                                tag="banner_install_btn",
                                width=-1,
                                height=self.s(28),
                                show=False
                            )
                            dpg.add_button(
                                label="How to Use",
                                callback=self.show_how_to_use_modal,
                                tag="banner_how_to_use_btn",
                                width=-1,
                                height=self.s(28),
                                show=False
                            )
            dpg.bind_item_theme("status_card", self.theme_status_card)
            dpg.bind_item_theme("status_text_group", self.theme_status_text_group)
            dpg.bind_item_theme("status_btn_group", self.theme_status_text_group)
            dpg.bind_item_theme("banner_install_btn", self.theme_banner_btn)
            dpg.bind_item_theme("banner_how_to_use_btn", self.theme_banner_btn)

            dpg.add_spacer(height=self.s(3))

            # --- INPUT DEVICE SELECTION ---
            dpg.add_text("Microphone Input:", color=[25, 38, 55])
            combo_items = list(self.device_map.keys())
            dpg.add_combo(
                items=combo_items,
                default_value=self._get_selected_input_label(),
                callback=self.on_input_changed,
                tag="input_combo",
                width=-1
            )
            dpg.add_text("", tag="input_selection_hint", wrap=self.s(490), color=[195, 115, 15], show=False)

            dpg.add_spacer(height=self.s(4))

            # --- MICROPHONE BOOST (0, 5, 10, 15 dB) ---
            dpg.add_text("Microphone Boost:", color=[25, 38, 55])
            with dpg.table(header_row=False, policy=dpg.mvTable_SizingStretchSame):
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(init_width_or_weight=1.0)
                dpg.add_table_column(init_width_or_weight=1.0)
                with dpg.table_row():
                    dpg.add_button(
                        label="0 dB",
                        width=-1,
                        height=self.s(30),
                        tag="btn_boost_0",
                        callback=lambda: self.set_mic_boost(0)
                    )
                    dpg.add_button(
                        label="+5 dB",
                        width=-1,
                        height=self.s(30),
                        tag="btn_boost_5",
                        callback=lambda: self.set_mic_boost(5)
                    )
                    dpg.add_button(
                        label="+10 dB",
                        width=-1,
                        height=self.s(30),
                        tag="btn_boost_10",
                        callback=lambda: self.set_mic_boost(10)
                    )
                    dpg.add_button(
                        label="+15 dB",
                        width=-1,
                        height=self.s(30),
                        tag="btn_boost_15",
                        callback=lambda: self.set_mic_boost(15)
                    )

            dpg.add_spacer(height=self.s(5))

            # --- VOICE SENSITIVITY THRESHOLD SLIDER ---
            dpg.add_text("Voice Sensitivity Threshold:", color=[25, 38, 55])
            dpg.add_slider_float(
                default_value=float(self.config.get("vad_threshold", 0.70)),
                min_value=0.40,
                max_value=0.90,
                format="%.2f",
                callback=self.on_vad_slider_changed,
                tag="slider_vad",
                width=-1,
                height=self.s(26)
            )

            dpg.add_spacer(height=self.s(4))

            # --- DEFAULT MICROPHONE SWITCH TOGGLE ---
            dpg.add_checkbox(
                label="Set as Default Microphone while active",
                default_value=self.config.get("auto_route", True),
                callback=self.on_auto_route_toggled,
                tag="chk_auto_route",
                show=False,
            )
            self._add_toggle_row(
                tag="chk_auto_route",
                label="Set as Default Microphone while active",
                initial_value=self.config.get("auto_route", True),
                on_click=lambda: self._on_toggle_switch_clicked("chk_auto_route")
            )

            dpg.add_spacer(height=self.s(6))

            # --- MUSIC & PERFORMANCE MODE TOGGLE ---
            dpg.add_checkbox(
                label="Music & Singing Mode (Bypasses AI filter, 800ms sustain)",
                default_value=self.config.get("music_mode", False),
                callback=self.on_music_mode_toggled,
                tag="chk_music_mode",
                show=False,
            )
            self._add_toggle_row(
                tag="chk_music_mode",
                label="Music & Singing Mode (Bypasses AI filter, 800ms sustain)",
                initial_value=self.config.get("music_mode", False),
                on_click=lambda: self._on_toggle_switch_clicked("chk_music_mode")
            )

            dpg.add_spacer(height=self.s(6))

            # --- AUTO STARTUP TOGGLE ---
            dpg.add_checkbox(
                label="Launch automatically on Windows startup",
                default_value=self.is_autostart_active,
                callback=self.on_autostart_toggled,
                tag="chk_autostart",
                show=False,
            )
            self._add_toggle_row(
                tag="chk_autostart",
                label="Launch automatically on Windows startup",
                initial_value=self.is_autostart_active,
                on_click=lambda: self._on_toggle_switch_clicked("chk_autostart")
            )

            dpg.add_spacer(height=self.s(6))

            # --- SINGLE ACTION BUTTON: START / STOP ---
            dpg.add_button(
                label="CANCEL NOISE",
                callback=self.toggle_stream,
                tag="btn_toggle",
                width=-1,
                height=self.s(50)
            )
            dpg.bind_item_theme("btn_toggle", self.theme_start_btn)

            dpg.add_spacer(height=self.s(4))

            # --- HEAR MYSELF / VOICE PREVIEW TEST ---
            dpg.add_button(
                label="Hear Myself (11s Voice Test)",
                callback=self.start_voice_test,
                tag="btn_voice_test",
                width=-1,
                height=self.s(32)
            )
            dpg.bind_item_theme("btn_voice_test", self.theme_voice_btn)

            dpg.add_spacer(height=self.s(4), tag="voice_test_spacer_toggle", show=False)

            self._add_toggle_row(
                tag="chk_voice_test_ai",
                label="Apply Noise Canceling to Voice Test Recording",
                initial_value=self.voice_test_ai_enabled,
                on_click=lambda: self._on_toggle_switch_clicked("chk_voice_test_ai"),
                show=False,
            )

            dpg.add_spacer(height=self.s(6))

            # --- COMPACT STATUS PILL (OPTION B) ---
            dpg.add_text(
                self._get_idle_status(),
                tag="active_notice",
                color=self._get_idle_color(),
                wrap=self.s(485)
            )

            dpg.add_spacer(height=self.s(6))
            dpg.add_separator()
            dpg.add_spacer(height=self.s(4))

            # --- FOOTER: CREATOR & SOCIAL LINKS ---
            with dpg.group(horizontal=True, tag="footer_sponsor_row"):
                dpg.add_text("Created by loredounipass", color=[85, 102, 125], tag="footer_creator_text")
                dpg.add_spacer(width=self.s(108))

                dpg.add_text("Follow Me", color=[85, 102, 125], tag="footer_follow_text")

                btn_dim = self.s(22)

                # GitHub
                if "github" in self.social_textures:
                    dpg.add_image_button(
                        "icon_github",
                        callback=lambda: webbrowser.open("https://github.com/loredounipass"),
                        tag="footer_github_btn",
                        width=btn_dim,
                        height=btn_dim,
                    )
                    dpg.bind_item_theme("footer_github_btn", self.theme_icon_btn)
                    with dpg.tooltip(parent="footer_github_btn"):
                        dpg.add_text("GitHub — click here")
                else:
                    dpg.add_button(
                        label="GitHub",
                        callback=lambda: webbrowser.open("https://github.com/loredounipass"),
                        tag="footer_github_btn",
                        width=self.s(55),
                        height=self.s(22),
                    )
                    dpg.bind_item_theme("footer_github_btn", self.theme_icon_btn)

                # Telegram
                if "telegram" in self.social_textures:
                    dpg.add_image_button(
                        "icon_telegram",
                        callback=lambda: webbrowser.open("https://t.me/deepnoisesupport"),
                        tag="footer_telegram_btn",
                        width=btn_dim,
                        height=btn_dim,
                    )
                    dpg.bind_item_theme("footer_telegram_btn", self.theme_icon_btn)
                    with dpg.tooltip(parent="footer_telegram_btn"):
                        dpg.add_text("Telegram Support — click here")
                else:
                    dpg.add_button(
                        label="Telegram",
                        callback=lambda: webbrowser.open("https://t.me/deepnoisesupport"),
                        tag="footer_telegram_btn",
                        width=self.s(60),
                        height=self.s(22),
                    )
                    dpg.bind_item_theme("footer_telegram_btn", self.theme_icon_btn)

                # TikTok
                if "tiktok" in self.social_textures:
                    dpg.add_image_button(
                        "icon_tiktok",
                        callback=lambda: webbrowser.open("https://www.tiktok.com/@erickcedeno00"),
                        tag="footer_tiktok_btn",
                        width=btn_dim,
                        height=btn_dim,
                    )
                    dpg.bind_item_theme("footer_tiktok_btn", self.theme_icon_btn)
                    with dpg.tooltip(parent="footer_tiktok_btn"):
                        dpg.add_text("TikTok — click here")
                else:
                    dpg.add_button(
                        label="TikTok",
                        callback=lambda: webbrowser.open("https://www.tiktok.com/@erickcedeno00"),
                        tag="footer_tiktok_btn",
                        width=self.s(55),
                        height=self.s(22),
                    )
                    dpg.bind_item_theme("footer_tiktok_btn", self.theme_icon_btn)

                # Instagram
                if "instagram" in self.social_textures:
                    dpg.add_image_button(
                        "icon_instagram",
                        callback=lambda: webbrowser.open("https://www.instagram.com/crypto_society00/?hl=en"),
                        tag="footer_instagram_btn",
                        width=btn_dim,
                        height=btn_dim,
                    )
                    dpg.bind_item_theme("footer_instagram_btn", self.theme_icon_btn)
                    with dpg.tooltip(parent="footer_instagram_btn"):
                        dpg.add_text("Instagram — click here")
                else:
                    dpg.add_button(
                        label="Instagram",
                        callback=lambda: webbrowser.open("https://www.instagram.com/crypto_society00/?hl=en"),
                        tag="footer_instagram_btn",
                        width=self.s(70),
                        height=self.s(22),
                    )
                    dpg.bind_item_theme("footer_instagram_btn", self.theme_icon_btn)

            dpg.bind_item_theme("footer_sponsor_row", self.theme_footer_row)

            # Bind specialized fonts to elements
            if self.font_btn:
                dpg.bind_item_font("btn_toggle", self.font_btn)
                btn_font = self.font_body if self.font_body else self.font_btn
                dpg.bind_item_font("btn_voice_test", btn_font)
                if dpg.does_item_exist("btn_voice_test_stop"):
                    dpg.bind_item_font("btn_voice_test_stop", btn_font)
                if dpg.does_item_exist("btn_voice_test_replay"):
                    dpg.bind_item_font("btn_voice_test_replay", btn_font)
            if self.font_notice:
                dpg.bind_item_font("active_notice", self.font_notice)
            if self.font_small:
                dpg.bind_item_font("footer_creator_text", self.font_small)

            # Bind header font to documentation titles
            if self.font_header:
                for doc_idx in range(1, 9):
                    doc_tag = f"doc_title_{doc_idx}"
                    if dpg.does_item_exist(doc_tag):
                        dpg.bind_item_font(doc_tag, self.font_header)
                if dpg.does_item_exist("doc_title_tip"):
                    dpg.bind_item_font("doc_title_tip", self.font_header)

            # Initialize boost button states
            self._update_boost_buttons_ui()

    def _pre_check_screen_fit(self):
        """Pre-check whether the desired viewport height fits the active monitor work area.
        Sets _viewport_needs_scroll flag before _build_main_layout is called."""
        _, _, _, work_h = self._get_work_area()
        margin_y = self.s(12)
        desired_h = self.s(652)
        max_h = max(self.s(400), work_h - margin_y * 2)
        self._viewport_needs_scroll = (desired_h > max_h)
        if self._viewport_needs_scroll:
            print(f"[GUI] Small screen detected: work area height {work_h}px, "
                  f"desired {desired_h}px — scrollbar will be enabled")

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
        # Fallback: SystemParametersInfo SPI_GETWORKAREA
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
        # Last resort: raw screen metrics
        try:
            sw = user32.GetSystemMetrics(0) or 1920
            sh = user32.GetSystemMetrics(1) or 1080
            return (0, 0, sw, sh)
        except Exception:
            return (0, 0, 1920, 1080)

    def _setup_viewport(self):
        """Creates and positions the DearPyGui viewport, clamped to the active monitor work area."""
        work_x, work_y, work_w, work_h = self._get_work_area()
        margin_x = self.s(16)
        margin_y = self.s(12)

        # Desired base dimensions (scaled by DPI)
        desired_w = self.s(520)
        desired_h = self.s(652)

        # Clamp to available work area so the window is always fully visible
        max_w = max(self.s(380), work_w - margin_x * 2)
        max_h = max(self.s(400), work_h - margin_y * 2)
        vp_w = min(desired_w, max_w)
        vp_h = min(desired_h, max_h)

        # Flag for the main layout: if we had to shrink, enable scrollbar
        self._viewport_needs_scroll = (vp_h < desired_h)
        self._work_area = (work_x, work_y, work_w, work_h)

        if self._viewport_needs_scroll:
            print(f"[GUI] Screen constrained: viewport {vp_w}x{vp_h} (desired {desired_w}x{desired_h}), scroll enabled")

        # Position: bottom-right of work area with margin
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
            decorated=True,
            clear_color=(224, 230, 238, 255),
        )
        dpg.setup_dearpygui()
        dpg.show_viewport()
        dpg.set_primary_window("main_window", True)

        # Render 3 layout frames to settle font glyphs, then fine-tune viewport height
        dpg.render_dearpygui_frame()
        dpg.render_dearpygui_frame()
        dpg.render_dearpygui_frame()
        try:
            rect_max = dpg.get_item_rect_max("footer_sponsor_row")
            diff = dpg.get_viewport_height() - dpg.get_viewport_client_height()
            auto_fit_h = int(rect_max[1] + self.s(26)) + diff
            # Clamp auto-fit height to the available work area
            auto_fit_h = min(auto_fit_h, max_h)
            if abs(auto_fit_h - dpg.get_viewport_height()) > 2:
                dpg.set_viewport_height(auto_fit_h)
                # If we clamped and content is taller, enable scrolling dynamically
                if auto_fit_h >= max_h:
                    self._viewport_needs_scroll = True
                    dpg.configure_item("main_window", no_scrollbar=False, no_scroll_with_mouse=False)
            dpg.render_dearpygui_frame()
        except Exception:
            pass

        # Re-query actual window size and reposition to bottom-right of work area
        try:
            hwnd = user32.FindWindowW(None, "DeepNoise - AI Noise Cancellation")
            if hwnd:
                apply_dwm_title_bar(hwnd)
                rect = wintypes.RECT()
                user32.GetWindowRect(hwnd, ctypes.byref(rect))
                win_w = rect.right - rect.left
                win_h = rect.bottom - rect.top

                # Ensure the window fits entirely within the work area
                if win_h > work_h - margin_y:
                    win_h = work_h - margin_y
                    user32.SetWindowPos(hwnd, 0, 0, 0, win_w, win_h,
                                        0x0002 | 0x0004)  # SWP_NOMOVE | SWP_NOZORDER
                    dpg.set_viewport_height(win_h)
                    self._viewport_needs_scroll = True
                    dpg.configure_item("main_window", no_scrollbar=False, no_scroll_with_mouse=False)

                # Final position: bottom-right, fully inside work area
                class MONITORINFO(ctypes.Structure):
                    _fields_ = [
                        ("cbSize", wintypes.DWORD),
                        ("rcMonitor", wintypes.RECT),
                        ("rcWork", wintypes.RECT),
                        ("dwFlags", wintypes.DWORD),
                    ]
                MONITOR_DEFAULTTONEAREST = 2
                hmon = user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
                mi = MONITORINFO()
                mi.cbSize = ctypes.sizeof(MONITORINFO)
                if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                    # Re-read actual window rect after possible resize
                    user32.GetWindowRect(hwnd, ctypes.byref(rect))
                    win_w = rect.right - rect.left
                    win_h = rect.bottom - rect.top
                    target_x = max(mi.rcWork.left, mi.rcWork.right - win_w - margin_x)
                    target_y = max(mi.rcWork.top, mi.rcWork.bottom - win_h - margin_y)
                    # Ensure top edge is not above work area
                    target_y = max(mi.rcWork.top, target_y)
                    user32.SetWindowPos(hwnd, 0, target_x, target_y, 0, 0, 0x0001 | 0x0004)  # SWP_NOSIZE | SWP_NOZORDER
                    self._fixed_x = target_x
                    self._fixed_y = target_y
                    self._fixed_w = win_w
                    self._fixed_h = win_h
                    self._lock_window_pos = True
        except Exception as e:
            print(f"[WARN] Failed to position window: {e}")

        self._update_cable_banner()
        self._update_selection_hint()

        if not self.is_vbcable_installed:
            dpg.show_item("modal_vbcable")

        # Start tray icon & window hook
        self._start_tray_icon()
        threading.Thread(target=self._setup_window_hook, daemon=True).start()
