"""
DeepNoise Audio Controller.
Manages audio stream lifecycle, device routing, hardware hotplug detection,
gain calculation, and stream health watchdog.
"""
import sys
import math
import time
import threading
from typing import Optional, List, Dict

import dearpygui.dearpygui as dpg
import sounddevice as sd

from src.devices import (
    get_input_devices,
    auto_select_input_device,
    check_vbcable_status,
    auto_select_output_device,
    is_laptop_microphone,
    find_matching_cable_input,
)
from src.stream import AudioEngine, create_engine_from_config
from src.audio_errors import explain_start_error
from src.autostart import set_autostart
from .assets import clean_device_label


def save_config(*args, **kwargs):
    """Saves configuration, respecting mocks on src.gui if present in test suites."""
    gui_mod = sys.modules.get("src.gui")
    if gui_mod and hasattr(gui_mod, "save_config"):
        return gui_mod.save_config(*args, **kwargs)
    from src.config import save_config as _sc
    return _sc(*args, **kwargs)


class AudioControllerMixin:
    """Mixin controlling audio devices, real-time routing, streaming engine, and hardware events."""

    def _release_state_lock(self):
        """Idempotently releases _state_lock without raising if already unlocked."""
        try:
            self._state_lock.release()
        except RuntimeError:
            pass

    def _teardown_engine_and_timers(self):
        """Unified teardown: halts background workers, cancels timers, and restores audio routing."""
        self._app_running = False
        self._cancel_voice_test = True
        for timer in (self._device_change_timer, self._vad_save_timer):
            if timer and timer.is_alive():
                try:
                    timer.cancel()
                except Exception:
                    pass
        if self.engine:
            try:
                self.engine.prepare_for_stop()
            except Exception:
                pass
            self.engine = None
        elif self.router and self.router.is_swapped:
            try:
                self.router.restore_original()
            except Exception:
                pass

    def _compute_current_gain(self) -> float:
        dev_name = ""
        try:
            if self.selected_input_idx is not None and self.selected_input_idx >= 0:
                dev_name = sd.query_devices(self.selected_input_idx)['name']
        except Exception:
            pass
        is_laptop_mic = is_laptop_microphone(dev_name, self.selected_input_idx)
        base_gain = 1.2 if is_laptop_mic else 1.0
        boost_mult = 10.0 ** (self.mic_boost_db / 20.0)
        return base_gain * boost_mult

    def set_mic_boost(self, boost_db: int):
        self.mic_boost_db = boost_db
        self.config["mic_boost_db"] = boost_db
        save_config(self.config)
        self._update_boost_buttons_ui()
        if self.engine:
            new_gain = self._compute_current_gain()
            self.engine.mic_gain = new_gain
            self.engine.mic_boost_db = float(boost_db)
            print(f"[GUI] Live Microphone Gain updated to: {new_gain:.2f}x (+{boost_db} dB)")

    def _get_windows_default_input(self) -> int:
        """Find the Windows default recording device index directly from WASAPI."""
        # 1. Query the WASAPI Host API's default_input_device (matches Windows Settings exactly)
        for api in sd.query_hostapis():
            if 'WASAPI' in api['name'] and api['default_input_device'] >= 0:
                wasapi_def = api['default_input_device']
                for d in self.input_devices:
                    if d['index'] == wasapi_def:
                        return d['index']
                try:
                    def_name = sd.query_devices(wasapi_def)['name']
                    for d in self.input_devices:
                        if d['name'] == def_name:
                            return d['index']
                except Exception:
                    pass

        # 2. General PortAudio default
        default_in = sd.default.device[0]
        for d in self.input_devices:
            if d['index'] == default_in:
                return d['index']

        return self.input_devices[0]['index'] if self.input_devices else default_in

    def _watchdog_loop(self):
        """Monitors stream health every 1.0s and triggers emergency mic restoration and debounced hotplug recovery if audio stalls."""
        while self._app_running:
            time.sleep(1.0)
            if self.is_running and self.engine and not self._is_rescanning:
                if not self.engine.is_stream_alive():
                    # Emergency Restore Vector (Watchdog): If stream dead while swapped, restore physical mic immediately
                    if self.router and self.router.is_swapped:
                        print("[WATCHDOG] Audio stream stalled while microphone swapped. Emergency restoring default capture...")
                        try:
                            self.router.restore_original()
                            self.set_status_pill("▲ Audio stream stalled • Restored physical mic", [195, 115, 15])
                        except Exception as e:
                            print(f"[WATCHDOG] Emergency restore error: {e}")
                    with self._device_change_lock:
                        if not self._device_change_timer or not self._device_change_timer.is_alive():
                            print("[WATCHDOG] Audio stream stalled or disconnected. Triggering rescan...")
                            self._device_change_timer = threading.Timer(0.3, self._handle_hardware_rescan)
                            self._device_change_timer.daemon = True
                            self._device_change_timer.start()

    def _refresh_devices(self, reinit_portaudio: bool = True):
        """Scans connected devices and updates status."""
        if reinit_portaudio and not self.is_running:
            try:
                sd._terminate()
                sd._initialize()
            except Exception:
                pass

        self.input_devices = get_input_devices()
        self.device_map = {}
        for d in self.input_devices:
            label = clean_device_label(d['name'])
            # Avoid duplicate keys if multiple devices have similar names
            if label in self.device_map:
                label = f"{label} #{d['index']}"
            self.device_map[label] = d['index']

        # Match persistent device identity by NAME first, then fallback
        if self.selected_input_name and self.selected_input_name in self.device_map:
            self.selected_input_idx = self.device_map[self.selected_input_name]
        elif self.selected_input_idx is not None and self.selected_input_idx in self.device_map.values():
            self.selected_input_name = self._get_selected_input_label()
        else:
            best_input = auto_select_input_device()
            self.selected_input_idx = best_input['index'] if (best_input and 'index' in best_input and best_input['index'] in self.device_map.values()) else self._get_windows_default_input()
            self.selected_input_name = self._get_selected_input_label()
            self.config["input_device_name"] = self.selected_input_name
            self.config["input_device_id"] = self.selected_input_idx
            save_config(self.config)

        self.is_vbcable_installed, cable_in, _ = check_vbcable_status(force_rescan=reinit_portaudio)
        matching_cable = find_matching_cable_input(self.selected_input_idx)
        if self.is_vbcable_installed and matching_cable:
            self.selected_output_idx = matching_cable['index']
            self.selected_output_name = matching_cable['name']
        elif self.is_vbcable_installed and cable_in:
            self.selected_output_idx = cable_in['index']
            self.selected_output_name = cable_in['name']
        else:
            target_out, _ = auto_select_output_device()
            self.selected_output_idx = target_out['index']
            self.selected_output_name = target_out.get('name', 'Default Output')

        if getattr(self, '_ui_built', False) and dpg.does_item_exist("input_combo"):
            combo_items = list(self.device_map.keys())
            current_label = self._get_selected_input_label()
            dpg.configure_item("input_combo", items=combo_items, default_value=current_label)
            self._update_selection_hint(current_label)

    def _on_device_change_event(self):
        """Debounced listener for Windows WM_DEVICECHANGE hotplug signals."""
        with self._device_change_lock:
            if self._device_change_timer and self._device_change_timer.is_alive():
                self._device_change_timer.cancel()
            # 600ms debounce allows Windows PnP audio stack to fully register endpoints
            self._device_change_timer = threading.Timer(0.6, self._handle_hardware_rescan)
            self._device_change_timer.daemon = True
            self._device_change_timer.start()

    def _handle_hardware_rescan(self):
        """Processes hardware changes, updates dropdown UI, and auto-switches to newly plugged mic if stopped."""
        print("[HARDWARE] Audio device change detected. Rescanning...")
        with self._device_change_lock:
            self._is_rescanning = True
            try:
                was_running = self.is_running
                if was_running and self.engine:
                    print("[HARDWARE] Pausing active stream for clean PortAudio reinitialization...")
                    self.engine.stop()
                    self.engine = None
                    self.is_running = False

                # Safe PortAudio reinitialization: no active streams exist right now
                try:
                    sd._terminate()
                    sd._initialize()
                except Exception as e:
                    print(f"[HARDWARE] PortAudio reinit error: {e}")

                old_devices = dict(self.device_map)
                self._refresh_devices(reinit_portaudio=False)
                new_devices = dict(self.device_map)

                added = set(new_devices.keys()) - set(old_devices.keys())
                removed = set(old_devices.keys()) - set(new_devices.keys())

                if added:
                    print(f"[HARDWARE] New microphone detected: {', '.join(added)}")
                    # If stream was stopped before the rescan, auto-select newly plugged microphone
                    if not was_running:
                        for label in added:
                            self.selected_input_idx = new_devices[label]
                            self.selected_input_name = label
                            self.config["input_device_name"] = label
                            self.config["input_device_id"] = self.selected_input_idx
                            save_config(self.config)
                            print(f"[HARDWARE] Auto-selected new microphone: {label}")
                            break
                    else:
                        # Edge Case 1.6: User plugs new USB headset while active mid-call.
                        # Update original_mic_id to the new headset, keeping CABLE Output default so call isn't interrupted.
                        if self.router and self.router.is_swapped:
                            guid, name = self.router.get_current_default_mic()
                            if guid and "cable" not in name.lower():
                                self.router.original_mic_id = guid
                                self.config["original_mic_id"] = guid
                                save_config(self.config)
                                print(f"[HARDWARE] Updated original_mic_id to new headset: {name}")

                if removed:
                    print(f"[HARDWARE] Microphone removed: {', '.join(removed)}")
                    # Name-based check: if active microphone was removed or is not in new devices
                    if self.selected_input_name in removed or self.selected_input_name not in new_devices:
                        self.selected_input_idx = self._get_windows_default_input()
                        self.selected_input_name = self._get_selected_input_label()
                        self.config["input_device_name"] = self.selected_input_name
                        self.config["input_device_id"] = self.selected_input_idx
                        save_config(self.config)
                        print(f"[HARDWARE] Active microphone disconnected. Fallback to: {self.selected_input_name} (index {self.selected_input_idx})")

                # If active device is in new devices, keep its index updated in case of index shifts
                if self.selected_input_name in new_devices:
                    self.selected_input_idx = new_devices[self.selected_input_name]

                # Validate output endpoint
                self.is_vbcable_installed, cable_in, _ = check_vbcable_status()
                if self.is_vbcable_installed and cable_in:
                    self.selected_output_idx = cable_in['index']
                    self.selected_output_name = cable_in['name']
                else:
                    target_out, _ = auto_select_output_device()
                    self.selected_output_idx = target_out['index']
                    self.selected_output_name = target_out.get('name', 'Default Output')

                # Update UI dropdown
                if getattr(self, '_ui_built', False) and dpg.does_item_exist("input_combo"):
                    combo_items = list(self.device_map.keys())
                    current_label = self._get_selected_input_label()
                    dpg.configure_item("input_combo", items=combo_items, default_value=current_label)

                self._update_cable_banner()

                # Seamlessly restart stream if it was running before
                if was_running and self._app_running:
                    acquired = self._state_lock.acquire(timeout=4.0)
                    if acquired:
                        try:
                            # Re-verify that user didn't stop the stream while rescan was running
                            if not self._app_running:
                                return
                            print(f"[HARDWARE] Resuming stream on [{self.selected_input_idx}] {self.selected_input_name} -> [{self.selected_output_idx}] {self.selected_output_name}")
                            self.engine = create_engine_from_config(
                                self.config,
                                self.selected_input_idx,
                                self.selected_output_idx,
                                router=self.router,
                            )
                            self.engine.start()
                            self.is_running = True
                            if self._ui_built:
                                dpg.configure_item("btn_toggle", label="STOP", enabled=True)
                                dpg.bind_item_theme("btn_toggle", self.theme_stop_btn)
                            self.set_status_pill("● AI Filter Active • Clean Voice Routed", [22, 138, 72])
                            self._update_tray_icon()
                            self._set_voice_test_button_state(False)
                        except Exception as e:
                            print(f"[HARDWARE] Failed to restart stream after rescan: {e}")
                            self.is_running = False
                            if self.engine:
                                try:
                                    self.engine.prepare_for_stop()
                                except Exception:
                                    pass
                                self.engine = None
                            if self._ui_built:
                                dpg.configure_item("btn_toggle", label="CANCEL NOISE", enabled=True)
                                dpg.bind_item_theme("btn_toggle", self.theme_start_btn)
                            self._set_voice_test_button_state(True)
                            self.set_status_pill(f"▲ {self._format_audio_error(e)}", [210, 45, 45])
                        finally:
                            self._release_state_lock()
                    else:
                        print("[HARDWARE] Could not acquire state lock to resume stream; aborting auto-restart.")

            except Exception as e:
                print(f"[HARDWARE] Error during hardware rescan: {e}")
            finally:
                self._is_rescanning = False

    def _get_selected_input_label(self) -> str:
        for label, idx in self.device_map.items():
            if idx == self.selected_input_idx:
                return label
        return list(self.device_map.keys())[0] if self.device_map else "No Microphone Detected"

    def on_input_changed(self, sender, app_data):
        """Handles user selecting a different microphone from dropdown (Option B: locked while active)."""
        if self.is_running or self._is_testing_voice or not self._state_lock.acquire(blocking=False):
            # Option B: Lock microphone switching while active/testing.
            # Revert dropdown value back to currently active microphone and warn user.
            current_label = self._get_selected_input_label()
            if dpg.does_item_exist("input_combo"):
                dpg.set_value("input_combo", current_label)
            self._update_selection_hint(current_label)
            self.set_status_pill("▲ Stop noise cancellation first to switch microphone.", [195, 115, 15])
            return

        try:
            if app_data in self.device_map:
                new_idx = self.device_map[app_data]
                self.selected_input_idx = new_idx
                self.selected_input_name = app_data
                matching_cable = find_matching_cable_input(new_idx)
                if self.is_vbcable_installed and matching_cable:
                    self.selected_output_idx = matching_cable['index']
                    self.selected_output_name = matching_cable['name']
                elif self.is_vbcable_installed:
                    target_out, _ = auto_select_output_device()
                    if target_out:
                        self.selected_output_idx = target_out['index']
                        self.selected_output_name = target_out.get('name', 'Default Output')
                print(f"[GUI] Switched microphone to: [{new_idx}] {app_data} (output: [{self.selected_output_idx}] {self.selected_output_name})")
                self.config["input_device_name"] = app_data
                self.config["input_device_id"] = new_idx
                self.config["output_device_name"] = self.selected_output_name
                self.config["output_device_id"] = self.selected_output_idx
                save_config(self.config)
                self._update_selection_hint(app_data)
                self.set_status_pill(f"● Microphone selected: {clean_device_label(app_data)}", [22, 138, 72])
        finally:
            self._release_state_lock()

    def _format_audio_error(self, e: Exception) -> str:
        """Translates technical PortAudio / driver exceptions into clear, actionable advice."""
        explained = explain_start_error(e)
        print(f"[AUDIO] Stream error [{explained.kind}] code={explained.code}: {explained.technical}")
        return f"{explained.title}. {explained.advice}"

    def _on_toggle_switch_clicked(self, tag: str):
        """Click dispatcher for custom toggle switches."""
        if tag == "chk_auto_route":
            curr = bool(self.config.get("auto_route", True))
            self.on_auto_route_toggled(tag, not curr)
            self._update_toggle_ui(tag, bool(self.config.get("auto_route", True)))
        elif tag == "chk_music_mode":
            curr = bool(self.config.get("music_mode", False))
            self.on_music_mode_toggled(tag, not curr)
            self._update_toggle_ui(tag, bool(self.config.get("music_mode", False)))
        elif tag == "chk_autostart":
            curr = getattr(self, "is_autostart_active", False)
            self.on_autostart_toggled(tag, not curr)
            self._update_toggle_ui(tag, self.is_autostart_active)
        elif tag == "chk_voice_test_ai":
            curr = getattr(self, "voice_test_ai_enabled", True)
            self.voice_test_ai_enabled = not curr
            self.config["voice_test_ai_enabled"] = self.voice_test_ai_enabled
            save_config(self.config)
            self._update_toggle_ui(tag, self.voice_test_ai_enabled)
            print(f"[VOICE TEST] AI filter in voice test: {self.voice_test_ai_enabled}")
            if getattr(self, '_is_testing_voice', False) and getattr(self, '_voice_test_state', '') == "playing":
                filter_status = "AI Filter ON" if self.voice_test_ai_enabled else "AI Filter OFF (Raw)"
                self.set_status_pill(f"◌ Voice Test: Playing ({filter_status})...", [20, 110, 200])

    def on_auto_route_toggled(self, sender, app_data):
        """Handles user toggling default microphone switch setting (Option B: locked while active)."""
        if self.is_running or self._is_testing_voice or not self._state_lock.acquire(blocking=False):
            # Option B: Lock auto-route preference while active/testing.
            # Revert checkbox value back to saved config setting and warn user.
            current_setting = self.config.get("auto_route", True)
            if dpg.does_item_exist("chk_auto_route"):
                dpg.set_value("chk_auto_route", current_setting)
            self.set_status_pill("▲ Stop noise cancellation first to change routing preference.", [240, 180, 50])
            return

        try:
            self.config["auto_route"] = bool(app_data)
            save_config(self.config)
            print(f"[GUI] Set as Default Microphone while active: {app_data}")
            if getattr(self, '_ui_built', False) is True and dpg.does_item_exist("chk_auto_route"):
                dpg.set_value("chk_auto_route", bool(app_data))
            self._update_toggle_ui("chk_auto_route", bool(app_data))
            if not self.is_running:
                self.set_status_pill(self._get_idle_status(), self._get_idle_color())
        finally:
            self._release_state_lock()

    def on_music_mode_toggled(self, sender, app_data):
        """Live toggle for Music & Performance Mode (bypasses RNNoise, extends hangover to 800ms)."""
        enabled = bool(app_data)
        self.config["music_mode"] = enabled
        save_config(self.config)
        print(f"[GUI] Music & Performance Mode: {'ENABLED' if enabled else 'DISABLED'}")
        if getattr(self, '_ui_built', False) is True and dpg.does_item_exist("chk_music_mode"):
            dpg.set_value("chk_music_mode", enabled)
        self._update_toggle_ui("chk_music_mode", enabled)
        if self.engine:
            if enabled:
                self.engine.denoise_enabled = False
                self.engine.gate.hangover_frames = int(800.0 / 10.0)
                self.engine.gate.decay_rate = math.exp(-10.0 / 250.0)
            else:
                self.engine.denoise_enabled = self.config.get("denoise_enabled", True)
                hangover = float(self.config.get("vad_hangover_ms", 320.0))
                decay = float(self.config.get("vad_decay_ms", 80.0))
                self.engine.gate.hangover_frames = int(hangover / 10.0)
                self.engine.gate.decay_rate = math.exp(-10.0 / decay)

    def on_autostart_toggled(self, sender, app_data):
        """Toggles automatic launch on Windows startup via HKCU Run registry key."""
        target = bool(app_data)
        success = set_autostart(target)
        if success:
            self.is_autostart_active = target
            self.config["start_with_windows"] = target
            save_config(self.config)
            print(f"[CONFIG] Start with Windows set to: {target}")
            if getattr(self, '_ui_built', False) is True and dpg.does_item_exist("chk_autostart"):
                dpg.set_value("chk_autostart", target)
            self._update_toggle_ui("chk_autostart", target)
            self.set_status_pill(
                f"● Windows Startup: {'Enabled' if target else 'Disabled'}",
                [22, 138, 72] if target else [90, 105, 125]
            )
        else:
            self.set_status_pill("▲ Failed to update Windows Startup setting", [210, 45, 45])

    def on_vad_slider_changed(self, sender, app_data):
        """Live thread-safe adjustment of VAD sensitivity without restarting stream."""
        new_val = round(float(app_data), 2)
        self.config["vad_threshold"] = new_val
        self.config["vad_customized"] = True
        if self.engine:
            self.engine.set_vad_threshold(new_val)
        with self._vad_timer_lock:
            if self._vad_save_timer and self._vad_save_timer.is_alive():
                self._vad_save_timer.cancel()
            self._vad_save_timer = threading.Timer(0.5, lambda: save_config(self.config))
            self._vad_save_timer.daemon = True
            self._vad_save_timer.start()

    def toggle_stream(self, sender=None, app_data=None):
        """
        Single toggle button handling Start and Stop with symmetric 3-second state lock.
        Spam-proof with thread locks and smooth status feedback.
        """
        if not self._app_running:
            return

        if self._is_testing_voice:
            self.set_status_pill("▲ Microphone voice test in progress. Please wait.", [195, 115, 15])
            return

        if not self._state_lock.acquire(blocking=False):
            # Already transitioning (locked) - ignore spam clicks
            return

        if not self.is_running:
            # START FLOW
            if self.selected_input_idx is None or self.selected_input_idx < 0:
                self.set_status_pill("▲ No microphone detected. Please connect a mic.", [210, 45, 45])
                self._release_state_lock()
                return
            if self.selected_output_idx is None or self.selected_output_idx < 0:
                self.set_status_pill("▲ No audio output device detected.", [210, 45, 45])
                self._release_state_lock()
                return

            if not self.is_vbcable_installed:
                # Dynamically re-verify before showing modal in case driver was just installed
                self._refresh_devices(reinit_portaudio=True)
                if not self.is_vbcable_installed:
                    self.show_install_modal()
                    self.set_status_pill("▲ Virtual Cable required to route clean voice.", [210, 45, 45])
                    self._release_state_lock()
                    return

            # Lock UI immediately into Starting state (Crimson Red button)
            dpg.configure_item("btn_toggle", label="Starting...", enabled=False)
            dpg.bind_item_theme("btn_toggle", self.theme_stop_btn)
            self._set_voice_test_button_state(False)
            self.set_status_pill("◌ Starting AI Filter • Routing to CABLE Output...", [195, 115, 15])

            def _start_worker():
                start_time = time.monotonic()
                success = False
                try:
                    self.engine = create_engine_from_config(
                        self.config,
                        self.selected_input_idx,
                        self.selected_output_idx,
                        router=self.router,
                    )
                    self.engine.start()
                    self.is_running = True
                    success = True

                    pair = getattr(self.engine, 'resolved_pair', None)
                    if pair:
                        if pair.input != self.selected_input_idx:
                            print(f"[GUI] Synchronizing selected input to resolved safe device [{pair.input}]")
                            self.selected_input_idx = pair.input
                            try:
                                self.selected_input_name = sd.query_devices(pair.input)['name']
                            except Exception:
                                pass
                        if pair.output != self.selected_output_idx:
                            self.selected_output_idx = pair.output
                            try:
                                self.selected_output_name = sd.query_devices(pair.output)['name']
                            except Exception:
                                pass
                        if dpg.does_item_exist("input_combo"):
                            dpg.configure_item("input_combo", default_value=self._get_selected_input_label())

                    self.config["input_device_id"] = self.selected_input_idx
                    self.config["input_device_name"] = self.selected_input_name
                    self.config["output_device_id"] = self.selected_output_idx
                    self.config["output_device_name"] = self.selected_output_name
                    save_config(self.config)
                    self._update_tray_icon()
                except Exception as e:
                    print(f"[ERROR] Failed to start stream: {e}")
                    if self.engine:
                        try:
                            self.engine.prepare_for_stop()
                        except Exception:
                            pass
                        self.engine = None
                    self.is_running = False
                    self.set_status_pill(f"▲ {self._format_audio_error(e)}", [210, 45, 45])
                finally:
                    # Enforce symmetric 3-second state lock
                    elapsed = time.monotonic() - start_time
                    remaining = max(0.0, 3.0 - elapsed)
                    if remaining > 0:
                        time.sleep(remaining)

                    if success and self.is_running:
                        dpg.configure_item("btn_toggle", label="STOP", enabled=True)
                        dpg.bind_item_theme("btn_toggle", self.theme_stop_btn)
                        pair = getattr(self.engine, 'resolved_pair', None)
                        if pair and pair.ambiguous:
                            self.set_status_pill("● Active • Default mic selected (Confirm in dropdown)", [195, 115, 15])
                        elif self.config.get("auto_route", True):
                            if getattr(self.engine, 'router_swap_success', True):
                                # Check if browsers need manual mic change
                                browser_warning = False
                                try:
                                    router = getattr(self.engine, 'router', self.router)
                                    if router and getattr(router, '_browser_needs_manual_change', False):
                                        browsers = getattr(router, '_browsers_needing_change', [])
                                        if browsers:
                                            browser_warning = True
                                            browser_names = ", ".join(browsers)
                                            self.set_status_pill(
                                                f"● Active • Set {browser_names} mic to 'Default' for auto-routing",
                                                [195, 115, 15]
                                            )
                                except Exception:
                                    pass
                                if not browser_warning:
                                    self.set_status_pill("● AI Filter Active • Clean Voice Routed", [22, 138, 72])
                            else:
                                self.set_status_pill("▲ AI Filter Active • Auto-Route Failed (Select CABLE in Apps)", [195, 115, 15])
                        else:
                            self.set_status_pill("● AI Filter Active • Manual Output Mode", [22, 138, 72])
                        self._set_voice_test_button_state(False)
                    else:
                        dpg.configure_item("btn_toggle", label="CANCEL NOISE", enabled=True)
                        dpg.bind_item_theme("btn_toggle", self.theme_start_btn)
                        self._set_voice_test_button_state(True)

                    self._release_state_lock()

            threading.Thread(target=_start_worker, daemon=True).start()

        else:
            # STOP FLOW
            # Lock UI immediately into Stopping state
            dpg.configure_item("btn_toggle", label="Stopping...", enabled=False)
            self.set_status_pill("◌ Restoring physical microphone...", [195, 115, 15])

            def _stop_worker():
                start_time = time.monotonic()
                try:
                    if self.engine:
                        self.engine.prepare_for_stop()
                        self.engine = None
                    elif self.router and self.router.is_swapped:
                        self.router.restore_original()
                    self.is_running = False
                    self._update_tray_icon()
                except Exception as e:
                    print(f"[ERROR] Failed to stop stream cleanly: {e}")
                finally:
                    # Enforce symmetric 3-second state lock
                    elapsed = time.monotonic() - start_time
                    remaining = max(0.0, 3.0 - elapsed)
                    if remaining > 0:
                        time.sleep(remaining)

                    dpg.configure_item("btn_toggle", label="CANCEL NOISE", enabled=True)
                    dpg.bind_item_theme("btn_toggle", self.theme_start_btn)
                    self._set_voice_test_button_state(True)
                    self.set_status_pill(self._get_idle_status(), self._get_idle_color())
                    self._release_state_lock()

            threading.Thread(target=_stop_worker, daemon=True).start()
