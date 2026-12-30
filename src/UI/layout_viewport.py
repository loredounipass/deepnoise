"""
DeepNoise UI Viewport Mixin.
Viewport overlay draw layer, monitor work-area queries, initial viewport
sizing, and borderless DWM-styled viewport setup.
"""

import os
import ctypes
import threading
from ctypes import wintypes

import dearpygui.dearpygui as dpg

from .assets import ICON_ICO_PATH
from .win32_window import apply_dwm_title_bar, apply_rounded_window_region, user32

class LayoutViewportMixin:
    """Mixin for viewport overlay, work-area detection, and viewport setup."""

    def _build_viewport_overlay(self, vp_w):
        """Constructs the viewport-level overlay draw layer (specular rim, button icons, combo accent, CANCEL LED)."""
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
                ("ov_icon_donations_main", "ui_icon_gift"),
                ("ov_icon_donations", "ui_icon_gift"),
                ("ov_icon_ai_asr", "ui_icon_ai_asr"),
            ]:
                if dpg.does_item_exist(tex_tag):
                    dpg.draw_image(tex_tag, [0, 0], [1, 1], tag=draw_tag, show=False)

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
