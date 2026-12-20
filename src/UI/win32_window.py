"""
DeepNoise Win32 Window Integration.
Handles DPI awareness, acrylic frosted glass, DWM title bar styling,
and Win32 window message hooks (minimize to tray, prevent resizing).
"""
import os
import sys
import time
import ctypes
from ctypes import wintypes
from typing import Optional

import dearpygui.dearpygui as dpg

from .assets import ICON_ICO_PATH

# Win32 Constants for System Tray Minimize/Close hook
user32 = ctypes.windll.user32
WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
GWLP_WNDPROC = -4
GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_EX_LAYERED = 0x00080000
LWA_ALPHA = 0x00000002
WM_CLOSE = 0x0010
WM_SYSCOMMAND = 0x0112
WM_NCHITTEST = 0x0084
WM_WINDOWPOSCHANGING = 0x0046
WM_MOVING = 0x0216
SC_MOVE = 0xF010
SC_MINIMIZE = 0xF020
SC_MAXIMIZE = 0xF030
HTCLIENT = 1
HTCAPTION = 2
SW_HIDE = 0
SW_RESTORE = 9
WS_MAXIMIZEBOX = 0x00010000
WS_THICKFRAME = 0x00040000
SWP_FRAMECHANGED = 0x0020
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_NOZORDER = 0x0004


class WINDOWPOS(ctypes.Structure):
    _fields_ = [
        ("hwnd", wintypes.HWND),
        ("hwndInsertAfter", wintypes.HWND),
        ("x", ctypes.c_int),
        ("y", ctypes.c_int),
        ("cx", ctypes.c_int),
        ("cy", ctypes.c_int),
        ("flags", wintypes.UINT),
    ]


class ACCENT_POLICY(ctypes.Structure):
    _fields_ = [
        ("AccentState", ctypes.c_int),
        ("AccentFlags", ctypes.c_int),
        ("GradientColor", ctypes.c_int),
        ("AnimationId", ctypes.c_int),
    ]


class WINDOWCOMPOSITIONATTRIBDATA(ctypes.Structure):
    _fields_ = [
        ("Attrib", ctypes.c_int),
        ("pvData", ctypes.c_void_p),
        ("cbData", ctypes.c_size_t),
    ]


user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
user32.SetWindowLongPtrW.restype = ctypes.c_void_p
user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.CallWindowProcW.restype = ctypes.c_longlong
user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD]
user32.SetLayeredWindowAttributes.restype = wintypes.BOOL


def init_dpi_awareness() -> tuple[int, float]:
    """
    Enables Windows Per-Monitor V2 DPI awareness and queries active monitor DPI.
    Prevents Windows DWM from bilinearly upscaling the window and blurring fonts.
    Returns (dpi, dpi_scale).
    """
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 (-4)
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            # Per-Monitor awareness (Windows 8.1+)
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass

    try:
        hdc = ctypes.windll.user32.GetDC(0)
        dpi = ctypes.windll.gdi32.GetDeviceCaps(hdc, 88)  # LOGPIXELSX
        ctypes.windll.user32.ReleaseDC(0, hdc)
        scale = max(1.0, dpi / 96.0)
        return dpi, scale
    except Exception:
        return 96, 1.0


def force_foreground_window(hwnd: int):
    """
    Bypasses Windows Foreground Lock Timeout (Anti-Focus-Stealing) via AttachThreadInput.
    Ensures the window is restored, brought to top, and granted foreground input focus.
    """
    if not hwnd or sys.platform != "win32":
        return
    try:
        user32_mod = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        fore_hwnd = user32_mod.GetForegroundWindow()
        fore_thread = user32_mod.GetWindowThreadProcessId(fore_hwnd, None)
        cur_thread = kernel32.GetCurrentThreadId()

        user32_mod.ShowWindow(hwnd, SW_RESTORE)
        if fore_thread and cur_thread and fore_thread != cur_thread:
            user32_mod.AttachThreadInput(cur_thread, fore_thread, True)
            user32_mod.BringWindowToTop(hwnd)
            user32_mod.SetForegroundWindow(hwnd)
            user32_mod.AttachThreadInput(cur_thread, fore_thread, False)
        else:
            user32_mod.BringWindowToTop(hwnd)
            user32_mod.SetForegroundWindow(hwnd)
    except Exception:
        try:
            ctypes.windll.user32.SetForegroundWindow(hwnd)
        except Exception:
            pass


def apply_dwm_title_bar(hwnd: int):
    """
    Applies Windows 10/11 Dark Mode, rounded corners, and custom dark colors
    to match the dark Apple Liquid Glass aesthetic.
    """
    if not hwnd or sys.platform != "win32":
        return
    try:
        dwmapi = ctypes.windll.dwmapi
        # DWMWA_USE_IMMERSIVE_DARK_MODE: 1 enables dark mode styling
        true_val = ctypes.c_int(1)
        if dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(true_val), ctypes.sizeof(true_val)) != 0:
            dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(true_val), ctypes.sizeof(true_val))

        # Windows 11+ attributes (ignored cleanly on Windows 10)
        if sys.getwindowsversion().build >= 22000:
            # DWMWA_WINDOW_CORNER_PREFERENCE = 33, DWMWCP_ROUND = 2
            corner_pref = ctypes.c_int(2)
            dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner_pref), ctypes.sizeof(corner_pref))

            # DWMWA_BORDER_COLOR: 34 (COLORREF RGB(67, 71, 82) -> 0x00524743)
            border_color = ctypes.c_int(0x00524743)
            dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border_color), ctypes.sizeof(border_color))

            # DWMWA_CAPTION_COLOR: 35 (COLORREF RGB(24, 26, 31) -> 0x001F1A18)
            caption_color = ctypes.c_int(0x001F1A18)
            dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(caption_color), ctypes.sizeof(caption_color))

            # DWMWA_TEXT_COLOR: 36 (COLORREF RGB(245, 245, 247) -> 0x00F7F5F5)
            text_color = ctypes.c_int(0x00F7F5F5)
            dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(text_color), ctypes.sizeof(text_color))
    except Exception as e:
        print(f"[WARN] Failed to apply DWM title bar styling: {e}")


def apply_rounded_window_region(hwnd: int, width: int, height: int, radius: int):
    """Applies rounded window clipping region on Windows 10 for borderless viewports."""
    if not hwnd or sys.platform != "win32":
        return
    try:
        if sys.getwindowsversion().build >= 22000:
            return
        gdi32 = ctypes.windll.gdi32
        r = max(2, int(radius))
        hrgn = gdi32.CreateRoundRectRgn(0, 0, int(width) + 1, int(height) + 1, r * 2, r * 2)
        if hrgn:
            if not user32.SetWindowRgn(hwnd, hrgn, True):
                gdi32.DeleteObject(hrgn)
    except Exception:
        pass


class WindowHookMixin:
    """Mixin providing Win32 subclassing, window positioning lock, and tray restore."""

    def minimize_to_tray(self):
        """Hides the window cleanly to the Windows notification area / system tray."""
        if getattr(self, "_hwnd", None):
            user32.ShowWindow(self._hwnd, SW_HIDE)
        else:
            try:
                dpg.minimize_viewport()
            except Exception:
                pass

    def restore_window(self):
        """Restores window from notification area / system tray and forces foreground focus."""
        if self._hwnd:
            if getattr(self, "_lock_window_pos", False) and self._fixed_x is not None:
                user32.SetWindowPos(
                    self._hwnd, 0,
                    self._fixed_x, self._fixed_y, 0, 0,
                    SWP_NOSIZE | SWP_NOZORDER
                )
            force_foreground_window(self._hwnd)

    def _setup_window_hook(self):
        """Subclass the DearPyGui window so Minimize and Close minimize to tray."""
        title = "DeepNoise - AI Noise Cancellation"
        self._hwnd = None
        for _ in range(40):
            self._hwnd = user32.FindWindowW(None, title)
            if self._hwnd:
                break
            time.sleep(0.05)

        if not self._hwnd:
            print("[WARN] DeepNoise window handle not found for subclassing.")
            return

        # Force foreground activation on initial launch
        force_foreground_window(self._hwnd)
        apply_dwm_title_bar(self._hwnd)

        # Disable Windows Maximize button and resizing frame for compact widget
        try:
            style = user32.GetWindowLongW(self._hwnd, GWL_STYLE)
            style &= ~WS_MAXIMIZEBOX
            style &= ~WS_THICKFRAME
            user32.SetWindowLongW(self._hwnd, GWL_STYLE, style)
            user32.SetWindowPos(self._hwnd, 0, 0, 0, 0, 0, SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER)

            # Remove Move and Maximize from System Menu
            hmenu = user32.GetSystemMenu(self._hwnd, False)
            if hmenu:
                user32.RemoveMenu(hmenu, SC_MOVE, 0)
                user32.RemoveMenu(hmenu, SC_MAXIMIZE, 0)
        except Exception as e:
            print(f"[WARN] Failed to configure window style: {e}")

        # Enable dark Apple-style liquid glass transparency & frosted blur behind
        try:
            ex_style = user32.GetWindowLongW(self._hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(self._hwnd, GWL_EXSTYLE, ex_style | WS_EX_LAYERED)
            # Alpha 250 (~98% opacity): crisp dark liquid glass while keeping subtle frosted depth
            user32.SetLayeredWindowAttributes(self._hwnd, 0, 250, LWA_ALPHA)

            # Apply Windows DWM Blur Behind accent policy with dark charcoal glass tint
            accent = ACCENT_POLICY()
            accent.AccentState = 3  # ACCENT_ENABLE_BLURBEHIND
            accent.AccentFlags = 2
            accent.GradientColor = 0xEB221D1B  # Dark #1B1D22 frosted liquid glass tint

            data = WINDOWCOMPOSITIONATTRIBDATA()
            data.Attrib = 19  # WCA_ACCENT_POLICY
            data.pvData = ctypes.cast(ctypes.pointer(accent), ctypes.c_void_p)
            data.cbData = ctypes.sizeof(accent)

            set_comp = getattr(user32, "SetWindowCompositionAttribute", None)
            if set_comp:
                set_comp(self._hwnd, ctypes.byref(data))
        except Exception as e:
            print(f"[WARN] Failed to apply glass transparency: {e}")

        # Ensure fixed position coordinates are captured and rounded region applied
        rect = wintypes.RECT()
        user32.GetWindowRect(self._hwnd, ctypes.byref(rect))
        cur_w = rect.right - rect.left
        cur_h = rect.bottom - rect.top
        if not getattr(self, "_lock_window_pos", False) or self._fixed_x is None:
            self._fixed_x = rect.left
            self._fixed_y = rect.top
            self._fixed_w = cur_w
            self._fixed_h = cur_h
            self._lock_window_pos = True
        apply_rounded_window_region(self._hwnd, cur_w, cur_h, self.s(10))

        WM_DEVICECHANGE = 0x0219
        WM_DEEPNOISE_RESTORE = user32.RegisterWindowMessageW("DEEPNOISE_RESTORE_WINDOW_MSG")

        def wndproc(hwnd, msg, wparam, lparam):
            if msg == WM_SYSCOMMAND:
                cmd = wparam & 0xFFF0
                if cmd == SC_MINIMIZE:
                    # Minimize -> Hide to system tray
                    user32.ShowWindow(hwnd, SW_HIDE)
                    return 0
                elif cmd == SC_MAXIMIZE:
                    # Maximize -> Block completely (fixed compact widget)
                    return 0
                elif cmd == SC_MOVE:
                    # Move -> Block completely (window position is locked)
                    return 0
            elif msg == WM_NCHITTEST:
                # Intercept title bar hit test so dragging cannot move the window,
                # while preserving clicks to focus and minimize/close buttons
                hit = user32.CallWindowProcW(self._old_wndproc, hwnd, msg, wparam, lparam)
                if hit == HTCAPTION:
                    return HTCLIENT
                return hit
            elif msg == WM_MOVING and getattr(self, "_lock_window_pos", False) and self._fixed_x is not None:
                rect_ptr = ctypes.cast(lparam, ctypes.POINTER(wintypes.RECT))
                rect_ptr.contents.left = self._fixed_x
                rect_ptr.contents.top = self._fixed_y
                rect_ptr.contents.right = self._fixed_x + self._fixed_w
                rect_ptr.contents.bottom = self._fixed_y + self._fixed_h
                return 1
            elif msg == WM_WINDOWPOSCHANGING and getattr(self, "_lock_window_pos", False) and self._fixed_x is not None:
                pos_ptr = ctypes.cast(lparam, ctypes.POINTER(WINDOWPOS))
                pos_ptr.contents.flags |= SWP_NOMOVE
                pos_ptr.contents.x = self._fixed_x
                pos_ptr.contents.y = self._fixed_y
                return user32.CallWindowProcW(self._old_wndproc, hwnd, msg, wparam, lparam)
            elif msg == WM_CLOSE:
                # Close button [X] -> Hide to system tray
                user32.ShowWindow(hwnd, SW_HIDE)
                return 0
            elif msg == 0x0011:  # WM_QUERYENDSESSION (Windows Shutdown / Restart Manager)
                return 1
            elif msg == 0x0016:  # WM_ENDSESSION (Windows Shutdown / Restart Manager)
                if wparam:
                    self._teardown_engine_and_timers()
                    dpg.stop_dearpygui()
                    return 0
            elif WM_DEEPNOISE_RESTORE and msg == WM_DEEPNOISE_RESTORE:
                self.restore_window()
                return 0
            elif msg == WM_DEVICECHANGE:
                self._on_device_change_event()
                return 1
            elif msg == 0x0082:  # WM_NCDESTROY
                self._teardown_engine_and_timers()
                # Cleanly unhook subclass procedure before window destruction
                user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, self._old_wndproc)
                return user32.CallWindowProcW(self._old_wndproc, hwnd, msg, wparam, lparam)
            return user32.CallWindowProcW(self._old_wndproc, hwnd, msg, wparam, lparam)

        self._wndproc_cb = WNDPROC(wndproc)
        self._old_wndproc = user32.SetWindowLongPtrW(self._hwnd, GWLP_WNDPROC, self._wndproc_cb)

        # Set window titlebar and taskbar icon explicitly via Win32
        WM_SETICON = 0x0080
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x00000010
        if os.path.exists(ICON_ICO_PATH):
            try:
                # Query Windows native icon metrics for small (titlebar/Task Manager) and large (Alt+Tab) icons
                cx_sm = user32.GetSystemMetrics(49) or 16  # SM_CXSMICON
                cy_sm = user32.GetSystemMetrics(50) or 16  # SM_CYSMICON
                cx_lg = user32.GetSystemMetrics(11) or 32  # SM_CXICON
                cy_lg = user32.GetSystemMetrics(12) or 32  # SM_CYICON

                hicon_sm = user32.LoadImageW(None, ICON_ICO_PATH, IMAGE_ICON, cx_sm, cy_sm, LR_LOADFROMFILE)
                hicon_lg = user32.LoadImageW(None, ICON_ICO_PATH, IMAGE_ICON, cx_lg, cy_lg, LR_LOADFROMFILE)
                if hicon_sm:
                    user32.SendMessageW(self._hwnd, WM_SETICON, 0, hicon_sm)
                if hicon_lg:
                    user32.SendMessageW(self._hwnd, WM_SETICON, 1, hicon_lg)
            except Exception:
                pass
