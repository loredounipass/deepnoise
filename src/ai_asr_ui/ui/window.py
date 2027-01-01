"""
AI ASR UI Window Orchestrator.
Hosts the standalone, resizable, movable, borderless anodized-silver
DearPyGui window with DPI-aware sizing, Win32 native HTCAPTION dragging,
edge resize hit-testing, and maximize/restore support.
"""

import ctypes
from ctypes import wintypes
import os
import sys
import time
from typing import Optional

import dearpygui.dearpygui as dpg

from src.UI.win32_window import (
    GWL_STYLE,
    GWLP_WNDPROC,
    SW_RESTORE,
    SWP_FRAMECHANGED,
    SWP_NOMOVE,
    SWP_NOZORDER,
    SWP_NOSIZE,
    WNDPROC,
    WS_MAXIMIZEBOX,
    WS_THICKFRAME,
    apply_rounded_window_region,
    init_dpi_awareness,
    user32,
)

from .assets import ICON_ICO_PATH
from ..controller import AsrControllerMixin
from .layout import AIAsrLayoutMixin
from .themes import AIAsrThemesMixin

WINDOW_TITLE = "DeepNoise - AI asr"
SW_MINIMIZE = 6
SW_MAXIMIZE = 3
WM_NCCALCSIZE = 0x0083
WM_NCHITTEST = 0x0084
WM_GETMINMAXINFO = 0x0024
WM_KEYDOWN = 0x0100
WM_CHAR = 0x0102
WM_NCLBUTTONDOWN = 0x00A1
WM_NCLBUTTONDBLCLK = 0x00A3
WM_LBUTTONUP = 0x0202
WM_CANCELMODE = 0x001F
HTCLIENT = 1
HTCAPTION = 2
HTLEFT = 10
HTRIGHT = 11
HTTOP = 12
HTTOPLEFT = 13
HTTOPRIGHT = 14
HTBOTTOM = 15
HTBOTTOMLEFT = 16
HTBOTTOMRIGHT = 17
WS_MINIMIZEBOX = 0x00020000
SWP_NOACTIVATE = 0x0010
_EDGE_HIT_CODES = frozenset(
    (HTLEFT, HTRIGHT, HTTOP, HTTOPLEFT, HTTOPRIGHT, HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT)
)


class MINMAXINFO(ctypes.Structure):
    _fields_ = [
        ("ptReserved", wintypes.POINT),
        ("ptMaxSize", wintypes.POINT),
        ("ptMaxPosition", wintypes.POINT),
        ("ptMinTrackSize", wintypes.POINT),
        ("ptMaxTrackSize", wintypes.POINT),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


_ENUM_WINDOWS_PROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class AIAsrUIWindow(AIAsrThemesMixin, AIAsrLayoutMixin, AsrControllerMixin):
    """Standalone resizable and movable silver Liquid Glass AI ASR UI window."""

    # INITIALIZES THE WINDOW STATE, DPI SCALE AND RESIZE-SMOOTHING TRACKING.
    def __init__(self):
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("deepnoise.ai.asr.1")
        except Exception:
            pass

        self.dpi, self.dpi_scale = init_dpi_awareness()
        self._hwnd: Optional[int] = None
        self._old_wndproc = None
        self._wndproc_cb = None
        self._alignment_settled = False
        self._history_open = False
        self._dpg_context_ready = False
        self._last_vp_size = (0, 0)
        self._min_w = self.s(520)
        self._min_h = self.s(380)
        self._vp_last_change_t = 0.0
        self._vp_finalize_pending = True
        self._vp_settle_s = 0.15
        self._edge_drag = None


    # SCALES A BASE PIXEL MEASUREMENT BY ACTIVE MONITOR DPI.
    def s(self, val: float) -> int:
        return max(1, int(round(val * self.dpi_scale)))


    # RETURNS ACTIVE MONITOR WORK AREA (X, Y, W, H).
    def _get_work_area(self):
        try:
            cursor_pos = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(cursor_pos))
            hmon = user32.MonitorFromPoint(cursor_pos, 2)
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
        return (0, 0, 1920, 1080)


    # COMPUTES CLAMPED INITIAL VIEWPORT SIZE AND CENTERED SCREEN COORDINATES.
    def _compute_viewport_geometry(self):
        wx, wy, ww, wh = self._get_work_area()
        margin = self.s(32)
        desired_w = self.s(720)
        desired_h = self.s(520)
        vp_w = min(desired_w, max(self._min_w, ww - margin))
        vp_h = min(desired_h, max(self._min_h, wh - margin))
        x_pos = wx + max(0, (ww - vp_w) // 2)
        y_pos = wy + max(0, (wh - vp_h) // 2)
        return vp_w, vp_h, x_pos, y_pos


    # MINIMIZES THE AI ASR WINDOW TO THE TASKBAR.
    def minimize_window(self, sender=None, app_data=None):
        if self._hwnd and sys.platform == "win32":
            user32.ShowWindow(self._hwnd, SW_MINIMIZE)
        else:
            try:
                dpg.minimize_viewport()
            except Exception:
                pass


    # TOGGLES BETWEEN MAXIMIZED (WORK-AREA) AND RESTORED WINDOW SIZES.
    def toggle_maximize_window(self, sender=None, app_data=None):
        if not self._hwnd or sys.platform != "win32":
            return
        if user32.IsZoomed(self._hwnd):
            user32.ShowWindow(self._hwnd, SW_RESTORE)
        else:
            user32.ShowWindow(self._hwnd, SW_MAXIMIZE)


    # STARTS A CUSTOM EDGE-RESIZE DRAG, REPLACING THE WIN32 MODAL SIZING LOOP.
    # The Win32 modal loop freezes the DearPyGui render loop until the drag
    # ends, so edge drags are applied from the render loop instead (see
    # _apply_edge_drag). Mouse capture keeps WM_MOUSEMOVE/UP flowing to the
    # window while the cursor leaves it.
    def _begin_edge_drag(self, hit: int):
        if not self._hwnd:
            return
        rect = wintypes.RECT()
        user32.GetWindowRect(self._hwnd, ctypes.byref(rect))
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        self._edge_drag = {
            "hit": hit,
            "sx": pt.x,
            "sy": pt.y,
            "left": rect.left,
            "top": rect.top,
            "w": rect.right - rect.left,
            "h": rect.bottom - rect.top,
        }
        try:
            user32.SetCapture(self._hwnd)
        except Exception:
            pass


    # STOPS THE CUSTOM EDGE-RESIZE DRAG AND RELEASES MOUSE CAPTURE.
    def _end_edge_drag(self):
        self._edge_drag = None
        try:
            user32.ReleaseCapture()
        except Exception:
            pass


    # APPLIES THE CURRENT CURSOR POSITION TO THE WINDOW RECT WHILE DRAGGING AN EDGE.
    # Runs once per render frame; SetWindowPos dispatches WM_SIZE synchronously
    # so DPG's internal viewport size updates before the next size check.
    def _apply_edge_drag(self):
        drag = self._edge_drag
        if drag is None or not self._hwnd:
            return
        if not (user32.GetAsyncKeyState(0x01) & 0x8000):
            self._end_edge_drag()
            return
        pt = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(pt))
        dx = pt.x - drag["sx"]
        dy = pt.y - drag["sy"]
        hit = drag["hit"]
        x = drag["left"]
        y = drag["top"]
        w = drag["w"]
        h = drag["h"]

        if hit in (HTLEFT, HTTOPLEFT, HTBOTTOMLEFT):
            new_x = x + dx
            new_w = w - dx
            if new_w < self._min_w:
                new_x = x + w - self._min_w
                new_w = self._min_w
            x, w = new_x, new_w
        if hit in (HTRIGHT, HTTOPRIGHT, HTBOTTOMRIGHT):
            w = max(self._min_w, w + dx)
        if hit in (HTTOP, HTTOPLEFT, HTTOPRIGHT):
            new_y = y + dy
            new_h = h - dy
            if new_h < self._min_h:
                new_y = y + h - self._min_h
                new_h = self._min_h
            y, h = new_y, new_h
        if hit in (HTBOTTOM, HTBOTTOMLEFT, HTBOTTOMRIGHT):
            h = max(self._min_h, h + dy)

        user32.SetWindowPos(self._hwnd, 0, x, y, w, h, SWP_NOZORDER | SWP_NOACTIVATE)


    # CLOSES ONLY THE AI ASR WINDOW CLEANLY.
    def close_window(self, sender=None, app_data=None):
        dpg.stop_dearpygui()


    # TOGGLES VISIBILITY OF THE LEFT FROSTED HISTORY DRAWER.
    def toggle_history(self, sender=None, app_data=None):
        if getattr(self, "_history_open", False):
            self.close_history()
        else:
            self._history_open = True
            if dpg.does_item_exist("asr_history_backdrop"):
                dpg.show_item("asr_history_backdrop")
            if dpg.does_item_exist("asr_history_panel"):
                dpg.show_item("asr_history_panel")


    # HIDES THE HISTORY DRAWER AND ITS FROSTED BACKDROP.
    def close_history(self, sender=None, app_data=None):
        self._history_open = False
        if dpg.does_item_exist("asr_history_panel"):
            dpg.hide_item("asr_history_panel")
        if dpg.does_item_exist("asr_history_backdrop"):
            dpg.hide_item("asr_history_backdrop")


    # FINDS THE VISIBLE WIN32 HWND BELONGING TO THIS PROCESS.
    def _find_own_hwnd(self) -> Optional[int]:
        hwnd = user32.FindWindowW(None, WINDOW_TITLE)
        if hwnd:
            return hwnd
        pid = os.getpid()
        found = []

        def _cb(h, lp):
            wpid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(h, ctypes.byref(wpid))
            if wpid.value == pid and user32.IsWindowVisible(h):
                found.append(h)
                return False
            return True

        cb = _ENUM_WINDOWS_PROC(_cb)
        user32.EnumWindows(cb, 0)
        return found[0] if found else None


    # CONFIGURES WIN32 DWM STYLING AND HOOKS WNDPROC ON THE UI THREAD FOR DRAG & RESIZE.
    def _setup_win32_resize_and_chrome(self, vp_w: int, vp_h: int):
        if sys.platform != "win32":
            return
        hwnd = self._find_own_hwnd()
        if not hwnd:
            return
        self._hwnd = hwnd

        try:
            style = user32.GetWindowLongW(hwnd, GWL_STYLE)
            style |= WS_THICKFRAME | WS_MAXIMIZEBOX | WS_MINIMIZEBOX
            user32.SetWindowLongW(hwnd, GWL_STYLE, style)
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER)

            if sys.getwindowsversion().build >= 22000:
                dwmapi = ctypes.windll.dwmapi
                dark_false = ctypes.c_int(0)
                dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_false), ctypes.sizeof(dark_false))
                corner_round = ctypes.c_int(2)
                dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(corner_round), ctypes.sizeof(corner_round))
                border_col = ctypes.c_int(0x00A08E82)
                dwmapi.DwmSetWindowAttribute(hwnd, 34, ctypes.byref(border_col), ctypes.sizeof(border_col))
            else:
                apply_rounded_window_region(hwnd, vp_w, vp_h, self.s(12))
        except Exception:
            pass

        def _wndproc(h, msg, wparam, lparam):
            if msg == WM_NCCALCSIZE and wparam:
                return 0

            if msg == WM_GETMINMAXINFO:
                try:
                    mmi = ctypes.cast(lparam, ctypes.POINTER(MINMAXINFO)).contents
                    mmi.ptMinTrackSize.x = self._min_w
                    mmi.ptMinTrackSize.y = self._min_h
                    hmon = user32.MonitorFromWindow(h, 2)
                    mi = MONITORINFO()
                    mi.cbSize = ctypes.sizeof(MONITORINFO)
                    if hmon and user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
                        mmi.ptMaxPosition.x = mi.rcWork.left - mi.rcMonitor.left
                        mmi.ptMaxPosition.y = mi.rcWork.top - mi.rcMonitor.top
                        mmi.ptMaxSize.x = mi.rcWork.right - mi.rcWork.left
                        mmi.ptMaxSize.y = mi.rcWork.bottom - mi.rcWork.top
                    return 0
                except Exception:
                    pass

            if msg == WM_NCHITTEST:
                x = ctypes.c_short(lparam & 0xFFFF).value
                y = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                rect = wintypes.RECT()
                if user32.GetWindowRect(h, ctypes.byref(rect)):
                    win_w = rect.right - rect.left
                    lx = x - rect.left
                    ly = y - rect.top

                    if not user32.IsZoomed(h):
                        b = self.s(8)
                        left = lx < b
                        right = lx >= win_w - b
                        top = ly < b
                        bottom = y >= rect.bottom - b
                        if top and left:
                            return HTTOPLEFT
                        if top and right:
                            return HTTOPRIGHT
                        if bottom and left:
                            return HTBOTTOMLEFT
                        if bottom and right:
                            return HTBOTTOMRIGHT
                        if left:
                            return HTLEFT
                        if right:
                            return HTRIGHT
                        if top:
                            return HTTOP
                        if bottom:
                            return HTBOTTOM

                    if not getattr(self, "_history_open", False):
                        m = getattr(self, "_metrics", None)
                        if m:
                            pad = m["bezel_pad"]
                            title_bottom = pad + 1 + m["title_h"]
                            btns_w = self.s(14) + self.s(26) * 4 + self.s(5) * 2 + self.s(8) + self.s(6)
                            if ly < title_bottom and lx < (win_w - pad - 1 - btns_w):
                                return HTCAPTION

                return HTCLIENT

            if msg == WM_NCLBUTTONDOWN and int(wparam) in _EDGE_HIT_CODES and not user32.IsZoomed(h):
                # Resize from the render loop instead of Win32's modal sizing
                # loop (which would freeze rendering until the drag ends).
                self._begin_edge_drag(int(wparam))
                return 0

            if msg == WM_NCLBUTTONDBLCLK and int(wparam) in _EDGE_HIT_CODES:
                return 0

            if msg in (WM_LBUTTONUP, WM_CANCELMODE) and self._edge_drag is not None:
                self._end_edge_drag()

            if getattr(self, "_editor_focused", False) and not getattr(self, "_history_open", False):
                if msg == WM_KEYDOWN:
                    vk = int(wparam)
                    ctrl = bool(user32.GetKeyState(0x11) & 0x8000)
                    shift = bool(user32.GetKeyState(0x10) & 0x8000)
                    handled_vks = {0x08, 0x0D, 0x23, 0x24, 0x25, 0x26, 0x27, 0x28, 0x2E}
                    if vk in handled_vks or (ctrl and vk in (ord("A"), ord("C"), ord("V"), ord("X"))):
                        self._editor_input_queue.append(("key", (vk, shift, ctrl)))
                        return 0
                elif msg == WM_CHAR:
                    codepoint = int(wparam)
                    ctrl = bool(user32.GetKeyState(0x11) & 0x8000)
                    if codepoint >= 32 and codepoint != 127 and not (ctrl and codepoint < 32):
                        self._editor_input_queue.append(("char", chr(codepoint)))
                        return 0

            return user32.CallWindowProcW(self._old_wndproc, h, msg, wparam, lparam)

        self._wndproc_cb = WNDPROC(_wndproc)
        self._old_wndproc = user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, self._wndproc_cb)


    # CONSTRUCTS THE AI ASR UI WINDOW AND ENTERS ITS DEARPYGUI RENDER LOOP.
    def build_and_run(self):
        vp_w, vp_h, x_pos, y_pos = self._compute_viewport_geometry()
        metrics = self._compute_layout_metrics(vp_w, vp_h)

        dpg.create_context()
        self._dpg_context_ready = True
        self._load_textures()
        self._setup_fonts()
        self._setup_themes()
        self._build_layout(metrics)
        self._init_asr_controller()

        ico = ICON_ICO_PATH if os.path.exists(ICON_ICO_PATH) else ""
        dpg.create_viewport(
            title=WINDOW_TITLE,
            small_icon=ico,
            large_icon=ico,
            width=vp_w,
            height=vp_h,
            min_width=self._min_w,
            min_height=self._min_h,
            x_pos=x_pos,
            y_pos=y_pos,
            resizable=True,
            decorated=False,
            clear_color=(212, 220, 230, 255),
        )
        dpg.setup_dearpygui()
        dpg.show_viewport()
        dpg.set_primary_window("asr_main_window", True)
        self._asr_sync_initial_ui()

        for _ in range(3):
            dpg.render_dearpygui_frame()
            self._sync_exact_text_alignments()

        self._setup_win32_resize_and_chrome(vp_w, vp_h)

        while dpg.is_dearpygui_running():
            if self._edge_drag is not None:
                self._apply_edge_drag()
            cur_w = dpg.get_viewport_client_width()
            cur_h = dpg.get_viewport_client_height()
            now = time.monotonic()
            if (cur_w, cur_h) != self._last_vp_size and cur_w >= self._min_w // 2 and cur_h >= self._min_h // 2:
                self._vp_last_change_t = now
                self._vp_finalize_pending = True
                self._relayout(cur_w, cur_h, finalize=False)
                if self._hwnd and sys.platform == "win32" and sys.getwindowsversion().build < 22000:
                    apply_rounded_window_region(self._hwnd, cur_w, cur_h, self.s(12))
            elif (
                self._vp_finalize_pending
                and (now - self._vp_last_change_t) >= self._vp_settle_s
            ):
                self._vp_finalize_pending = False
                self._relayout(cur_w, cur_h, finalize=True)
            self._asr_poll()
            self._sync_exact_text_alignments()
            dpg.render_dearpygui_frame()

        self._asr_shutdown()
        dpg.destroy_context()


# INITIALIZES AND LAUNCHES THE STANDALONE AI ASR UI WINDOW.
def launch_ai_asr_window():
    win = AIAsrUIWindow()
    win.build_and_run()