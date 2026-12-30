"""
DeepNoise GUI Application Master Orchestrator.
Composes technical submodules and mixins into the unified DeepNoiseGUI class.
"""
import ctypes
import os
import signal
import subprocess
import sys
import threading
from typing import Optional, List, Dict

import numpy as np
import pystray
import dearpygui.dearpygui as dpg

from src.config import load_config
from src.router import SmartMicRouter
from src.autostart import is_autostart_enabled, sync_autostart_with_config
from src.stream import AudioEngine

from .assets import ensure_app_icon_ico
from .win32_window import init_dpi_awareness, force_foreground_window, user32, WindowHookMixin
from .themes import ThemesMixin
from .components import UIComponentsMixin
from .modals import ModalsMixin
from .audio_controller import AudioControllerMixin
from .voice_test import VoiceTestMixin
from .tray import TrayIconMixin
from .layout import UILayoutMixin


class DeepNoiseGUI(
    AudioControllerMixin,
    VoiceTestMixin,
    TrayIconMixin,
    WindowHookMixin,
    ModalsMixin,
    UIComponentsMixin,
    ThemesMixin,
    UILayoutMixin,
):
    """
    Unified DeepNoise Desktop GUI Application.
    Orchestrates real-time AI noise cancellation, device hotplugging,
    compact widget viewport, system tray, and voice testing studio.
    """

    def __init__(self):
        # Explicit AppUserModelID ensures Windows Taskbar pins the custom icon instead of python.exe
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("deepnoise.ai.noisecancellation.1")
        except Exception:
            pass

        ensure_app_icon_ico()

        # Ensure Start Menu shortcut and Windows Recent registration
        try:
            from src.shortcut import ensure_shortcut_and_recent
            ensure_shortcut_and_recent()
        except Exception as e:
            print(f"[WARN] Failed to configure shortcut / recent: {e}")

        # 1. Detect and apply monitor DPI scaling
        self.dpi, self.dpi_scale = init_dpi_awareness()
        print(f"[GUI] Active Monitor DPI: {self.dpi} (DPI Scale: {self.dpi_scale:.2f}x)")

        self.config = load_config()
        self.router = SmartMicRouter(self.config)
        self.is_autostart_active = bool(self.config.get("start_with_windows", True))
        try:
            sync_autostart_with_config(self.config)
            self.is_autostart_active = is_autostart_enabled()
        except Exception:
            pass
        self.mic_boost_db = int(self.config.get("mic_boost_db", 0))
        self.engine: Optional[AudioEngine] = None
        self.is_running = False
        self._is_testing_voice = False
        self._state_lock = threading.Lock()
        self._vad_timer_lock = threading.Lock()
        self._vad_save_timer: Optional[threading.Timer] = None
        self._cancel_voice_test = False
        self.voice_test_ai_enabled = bool(self.config.get("voice_test_ai_enabled", True))
        self._voice_test_raw_audio: Optional[np.ndarray] = None
        self._voice_test_clean_audio: Optional[np.ndarray] = None
        self._has_saved_voice_test = False
        self._voice_test_state = "idle"
        self._voice_test_stage = "idle"
        self._finish_recording_early = False

        self.input_devices: List[Dict] = []
        self.device_map: Dict[str, int] = {}
        self.selected_input_name: Optional[str] = self.config.get("input_device_name")
        self.selected_output_name: Optional[str] = self.config.get("output_device_name")
        self.selected_input_idx: Optional[int] = self.config.get("input_device_id")
        self.selected_output_idx: Optional[int] = self.config.get("output_device_id")
        self.is_vbcable_installed = False
        self.has_icon_texture = False
        self._ui_built = False
        self._app_running = True
        self._is_rescanning = False

        self._hwnd: Optional[int] = None
        self._old_wndproc = None
        self._wndproc_cb = None
        self._fixed_x: Optional[int] = None
        self._fixed_y: Optional[int] = None
        self._fixed_w: Optional[int] = None
        self._fixed_h: Optional[int] = None
        self._lock_window_pos: bool = False
        self._tray_icon: Optional[pystray.Icon] = None
        self._device_change_timer: Optional[threading.Timer] = None
        self._device_change_lock = threading.Lock()

        self._active_view = "main"
        self._slide_anim = None
        self._how_to_use_step = 0
        self._vad_dragging = False
        self._last_synced_status = None
        self._ai_asr_proc: Optional[subprocess.Popen] = None

        self._refresh_devices()

        # Start stream health watchdog
        threading.Thread(target=self._watchdog_loop, daemon=True).start()

    def s(self, val: float) -> int:
        """Scale pixel value according to active monitor DPI."""
        return max(1, int(round(val * self.dpi_scale)))

    def open_ai_asr(self, sender=None, app_data=None):
        """Opens the standalone AI ASR UI window in a separate process (or focuses it if open)."""
        if sys.platform == "win32":
            try:
                existing_hwnd = user32.FindWindowW(None, "DeepNoise - AI asr")
                if existing_hwnd:
                    force_foreground_window(existing_hwnd)
                    return
            except Exception:
                pass

        proc = getattr(self, "_ai_asr_proc", None)
        if proc is not None and proc.poll() is None:
            return

        try:
            if getattr(sys, "frozen", False):
                cmd = [sys.executable, "--ai-asr"]
                cwd = os.path.dirname(sys.executable)
            else:
                cmd = [sys.executable, "-m", "src.ai_asr_ui"]
                cwd = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            self._ai_asr_proc = subprocess.Popen(cmd, cwd=cwd)
        except Exception as e:
            print(f"[GUI] Failed to launch AI ASR UI window: {e}")

    def build_ui(self):
        """Constructs widgets, themes, viewport, and enters DearPyGui event loop."""
        dpg.create_context()
        self._ui_built = True

        # Pre-compute whether the screen is too small for the full layout
        # so _build_main_layout can enable scrollbar if needed
        self._pre_check_screen_fit()

        self._load_textures()
        self._setup_fonts()
        self._setup_themes()
        self._build_main_layout()
        self._build_modals()
        self._setup_viewport()

        # Handle terminal signals cleanly (Ctrl+C / SIGINT / SIGTERM)
        def _sig_handler(sig, frame):
            print("\n[GUI] Terminal exit signal received. Closing cleanly...")
            dpg.stop_dearpygui()

        try:
            signal.signal(signal.SIGINT, _sig_handler)
            signal.signal(signal.SIGTERM, _sig_handler)
        except Exception:
            pass

        # Run UI event loop with per-frame slide transitions and custom widget sync
        while dpg.is_dearpygui_running():
            self._on_render_frame()
            dpg.render_dearpygui_frame()

        # Teardown background workers and restore audio before destroying DPG context
        self._teardown_engine_and_timers()
        if self._tray_icon:
            try:
                self._tray_icon.stop()
            except Exception:
                pass

        dpg.destroy_context()


# Backwards compatibility alias
GetsuGUI = DeepNoiseGUI


def launch_gui():
    """Initializes and launches the DeepNoise GUI application."""
    app = DeepNoiseGUI()
    app.build_ui()
