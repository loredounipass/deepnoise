"""
DeepNoise System Tray Integration.
Manages notification area icon, right-click menu, and background tray loop.
"""
import threading
from typing import Optional
import pystray
from pystray import MenuItem as item, Menu
import dearpygui.dearpygui as dpg

from .assets import create_tray_icon_image


class TrayIconMixin:
    """Mixin for Windows system notification area (System Tray) management."""

    def _update_tray_icon(self):
        """Updates tray icon state color dot and tooltip text."""
        if getattr(self, '_tray_icon', None):
            self._tray_icon.icon = create_tray_icon_image(self.is_running)
            self._tray_icon.title = f"DeepNoise: {'Active' if self.is_running else 'Stopped'}"

    def _start_tray_icon(self):
        """Starts system tray icon in background thread."""
        def on_open(icon, itm):
            self.restore_window()

        def on_toggle(icon, itm):
            self.toggle_stream()

        def on_exit(icon, itm):
            print("[APP] Exiting DeepNoise...")
            self._teardown_engine_and_timers()
            icon.stop()
            dpg.stop_dearpygui()

        menu = Menu(
            item("Open DeepNoise", on_open, default=True),
            item("Toggle Start / Stop", on_toggle),
            pystray.Menu.SEPARATOR,
            item("Exit", on_exit),
        )

        self._tray_icon = pystray.Icon("deepnoise", create_tray_icon_image(self.is_running), "DeepNoise Noise Cancellation", menu)
        threading.Thread(target=self._tray_icon.run, daemon=True).start()
