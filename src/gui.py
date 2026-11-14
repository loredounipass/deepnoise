"""
DeepNoise Desktop GUI Application.
Main entry point and facade delegating to the modularized src.UI package.
Architecture:
- src.UI.app: Master orchestrator (DeepNoiseGUI)
- src.UI.audio_controller: Streaming engine, device selection & audio routing
- src.UI.voice_test: 11s RAM Voice Test studio & live A/B preview
- src.UI.layout: Main window layout, controls, and viewport
- src.UI.modals: VB-Cable setup and How to Use documentation
- src.UI.components: Toggle switches, status indicators, and hints
- src.UI.themes: Apple Liquid Glass translucent styling & fonts
- src.UI.win32_window: Win32 DPI awareness, DWM titlebar & window hooks
- src.UI.tray: Windows notification area (System Tray) management
- src.UI.assets: Icons, textures, and device label formatters
"""
import sys
import dearpygui.dearpygui as dpg

from src.config import load_config, save_config
from src.UI.app import DeepNoiseGUI, GetsuGUI, launch_gui
from src.UI.assets import (
    clean_device_label,
    ensure_app_icon_ico,
    create_tray_icon_image,
    _image_to_dpg_texture,
    APP_DIR,
    ICON_PNG_PATH,
    ICON_ICO_PATH,
)
from src.UI.win32_window import (
    init_dpi_awareness,
    force_foreground_window,
    apply_dwm_title_bar,
)

__all__ = [
    "DeepNoiseGUI",
    "GetsuGUI",
    "launch_gui",
    "dpg",
    "load_config",
    "save_config",
    "clean_device_label",
    "init_dpi_awareness",
    "force_foreground_window",
    "apply_dwm_title_bar",
    "ensure_app_icon_ico",
    "create_tray_icon_image",
    "_image_to_dpg_texture",
    "APP_DIR",
    "ICON_PNG_PATH",
    "ICON_ICO_PATH",
]


if __name__ == "__main__":
    from src.single_instance import activate_existing_instance
    if activate_existing_instance():
        sys.exit(0)
    launch_gui()
