"""
Unit Tests for DeepNoise UI Architecture and Modular Submodules.
Validates src.UI package, src.gui facade, component behavior, audio controller,
voice test state machine, and Win32 integration.
"""
import unittest
from unittest.mock import MagicMock, patch
import threading
import numpy as np


class TestDeepNoiseUIExports(unittest.TestCase):
    """Verifies that all facade and package re-exports are fully backwards-compatible."""

    def test_gui_module_facade_exports(self):
        import src.gui as gui
        self.assertTrue(hasattr(gui, "DeepNoiseGUI"))
        self.assertTrue(hasattr(gui, "GetsuGUI"))
        self.assertTrue(hasattr(gui, "launch_gui"))
        self.assertTrue(hasattr(gui, "dpg"))
        self.assertTrue(hasattr(gui, "save_config"))
        self.assertTrue(hasattr(gui, "clean_device_label"))
        self.assertTrue(hasattr(gui, "init_dpi_awareness"))
        self.assertIs(gui.GetsuGUI, gui.DeepNoiseGUI)

    def test_ui_package_exports(self):
        import src.UI as ui
        from src.gui import DeepNoiseGUI
        self.assertIs(ui.DeepNoiseGUI, DeepNoiseGUI)
        self.assertIs(ui.GetsuGUI, DeepNoiseGUI)
        self.assertTrue(callable(ui.launch_gui))

    def test_deepnoise_gui_method_composition(self):
        from src.gui import DeepNoiseGUI
        expected_methods = [
            "build_ui", "s", "toggle_stream", "start_voice_test", "stop_voice_test",
            "replay_voice_test", "set_mic_boost", "on_input_changed",
            "on_auto_route_toggled", "on_music_mode_toggled", "on_autostart_toggled",
            "on_vad_slider_changed", "show_install_modal", "show_how_to_use_modal",
            "set_status_pill", "restore_window"
        ]
        for method_name in expected_methods:
            self.assertTrue(
                hasattr(DeepNoiseGUI, method_name),
                f"DeepNoiseGUI missing method: {method_name}"
            )


class TestUIAssets(unittest.TestCase):
    """Tests utility functions in src.UI.assets."""

    def test_clean_device_label(self):
        from src.UI.assets import clean_device_label
        raw = "Microphone (Realtek Audio) (Windows WASAPI)"
        self.assertEqual(clean_device_label(raw), "Microphone (Realtek Audio)")

        raw_mme = "Headset Mic (MME)"
        self.assertEqual(clean_device_label(raw_mme), "Headset Mic")

        long_name = "A" * 60
        cleaned = clean_device_label(long_name)
        self.assertTrue(len(cleaned) <= 52)
        self.assertTrue(cleaned.endswith("..."))

    def test_prepare_social_icon(self):
        import os
        from src.UI.assets import prepare_social_icon, APP_DIR
        for kind, fname in [("github", "github.jfif"), ("telegram", "telegram.jpg"), ("tiktok", "tiktok.avif"), ("instagram", "instagram.webp")]:
            fpath = os.path.join(APP_DIR, "assets", "images", fname)
            if os.path.exists(fpath):
                img = prepare_social_icon(fpath, kind, 24)
                self.assertEqual(img.size, (24, 24))
                self.assertEqual(img.mode, "RGBA")


class TestUIComponents(unittest.TestCase):
    """Tests UI indicators, status pills, and idle state helpers in src.UI.components."""

    def test_idle_status_and_color_installed(self):
        from src.UI.components import UIComponentsMixin
        comp = UIComponentsMixin()
        comp.is_vbcable_installed = True
        comp.config = {"auto_route": True}

        self.assertIn("Default Mic Routing ON", comp._get_idle_status())
        self.assertEqual(comp._get_idle_color(), [90, 105, 125])

    def test_idle_status_and_color_uninstalled(self):
        from src.UI.components import UIComponentsMixin
        comp = UIComponentsMixin()
        comp.is_vbcable_installed = False
        comp.config = {"auto_route": True}

        self.assertIn("Virtual Cable required", comp._get_idle_status())
        self.assertEqual(comp._get_idle_color(), [195, 115, 15])

    def test_set_status_pill(self):
        from src.UI.components import UIComponentsMixin
        comp = UIComponentsMixin()
        comp._ui_built = True

        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.set_value") as mock_set_val, \
             patch("dearpygui.dearpygui.configure_item") as mock_cfg:
            comp.set_status_pill("Test Notice", [22, 138, 72])
            mock_set_val.assert_called_once_with("active_notice", "Test Notice")
            mock_cfg.assert_called_once_with("active_notice", color=[22, 138, 72])


class TestAudioControllerLogic(unittest.TestCase):
    """Tests audio controller calculations and toggles in src.UI.audio_controller."""

    def test_compute_current_gain_laptop_mic(self):
        from src.UI.audio_controller import AudioControllerMixin
        controller = AudioControllerMixin()
        controller.selected_input_idx = 0
        controller.mic_boost_db = 0

        with patch("sounddevice.query_devices", return_value={"name": "Microphone Array (Intel Smart Sound)"}), \
             patch("src.UI.audio_controller.is_laptop_microphone", return_value=True):
            gain = controller._compute_current_gain()
            self.assertAlmostEqual(gain, 1.2, places=2)

    def test_compute_current_gain_with_boost(self):
        from src.UI.audio_controller import AudioControllerMixin
        controller = AudioControllerMixin()
        controller.selected_input_idx = 0
        controller.mic_boost_db = 6  # ~2x boost

        with patch("sounddevice.query_devices", return_value={"name": "Yeti USB Microphone"}), \
             patch("src.UI.audio_controller.is_laptop_microphone", return_value=False):
            gain = controller._compute_current_gain()
            # 1.0 * 10^(6/20) = 1.0 * 1.995 = ~2.0
            self.assertAlmostEqual(gain, 1.995, places=2)

    def test_set_mic_boost_updates_config_and_engine(self):
        from src.UI.audio_controller import AudioControllerMixin
        controller = AudioControllerMixin()
        controller.config = {"mic_boost_db": 0}
        controller._update_boost_buttons_ui = MagicMock()
        mock_engine = MagicMock()
        controller.engine = mock_engine
        controller.selected_input_idx = 0
        controller.mic_boost_db = 0

        with patch("src.UI.audio_controller.save_config") as mock_save, \
             patch.object(controller, "_compute_current_gain", return_value=3.16):
            controller.set_mic_boost(10)
            self.assertEqual(controller.mic_boost_db, 10)
            self.assertEqual(controller.config["mic_boost_db"], 10)
            mock_save.assert_called_once()
            self.assertEqual(mock_engine.mic_gain, 3.16)
            self.assertEqual(mock_engine.mic_boost_db, 10.0)


class TestVoiceTestStateMachine(unittest.TestCase):
    """Tests the 2-step voice test state flow in src.UI.voice_test."""

    def test_hear_myself_prepares_test_stage(self):
        from src.UI.voice_test import VoiceTestMixin
        vt = VoiceTestMixin()
        vt._is_testing_voice = False
        vt._voice_test_stage = "idle"
        vt.theme_voice_btn = 123
        vt.set_status_pill = MagicMock()

        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.configure_item") as mock_cfg, \
             patch("dearpygui.dearpygui.bind_item_theme") as mock_theme:
            vt.start_voice_test()
            self.assertEqual(vt._voice_test_stage, "prepared")
            # Should configure button as 'Start Test'
            mock_cfg.assert_any_call("btn_voice_test", label="Start Test", width=-1, enabled=True)
            mock_theme.assert_called_with("btn_voice_test", 123)
            vt.set_status_pill.assert_called_once()

    def test_stop_voice_test_resets_to_idle(self):
        from src.UI.voice_test import VoiceTestMixin
        vt = VoiceTestMixin()
        vt._is_testing_voice = True
        vt._cancel_voice_test = False
        vt._voice_test_stage = "running"
        vt._set_voice_test_button_state = MagicMock()

        vt.stop_voice_test()
        self.assertTrue(vt._cancel_voice_test)
        self.assertEqual(vt._voice_test_stage, "idle")
        vt._set_voice_test_button_state.assert_called_once_with(True)


if __name__ == "__main__":
    unittest.main()
