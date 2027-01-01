"""
Unit Tests for DeepNoise UI Architecture and Modular Submodules.
Validates src.UI package, src.gui facade, component behavior, audio controller,
voice test state machine, and Win32 integration.
"""
import unittest
from unittest.mock import MagicMock, patch
import threading
import time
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


class TestAIAsrUIModule(unittest.TestCase):
    """Tests modular AI ASR UI package exports and launch wiring."""

    def test_ai_asr_ui_exports(self):
        from src.ai_asr_ui import AIAsrUIWindow, launch_ai_asr_window
        self.assertTrue(callable(launch_ai_asr_window))
        self.assertTrue(hasattr(AIAsrUIWindow, "build_and_run"))

    def test_open_ai_asr_launches_subprocess_when_not_open(self):
        from src.gui import DeepNoiseGUI
        gui = DeepNoiseGUI.__new__(DeepNoiseGUI)
        gui._ai_asr_proc = None

        with patch("src.UI.app.user32.FindWindowW", return_value=0), \
             patch("src.UI.app.subprocess.Popen") as mock_popen:
            gui.open_ai_asr()
            mock_popen.assert_called_once()
            cmd = mock_popen.call_args[0][0]
            self.assertIn("src.ai_asr_ui", cmd)

    def test_asr_left_controls_hitboxes_do_not_overlap(self):
        from src.ai_asr_ui.ui.window import AIAsrUIWindow
        win = AIAsrUIWindow()
        cg = win._compute_left_controls_geom(400, 500)
        self.assertLess(cg["sw_hit_x"] + cg["sw_hit_w"], cg["mic_hit_x"])

    def test_asr_controller_toggle_language_and_recording_guard(self):
        from src.ai_asr_ui.ui.window import AIAsrUIWindow
        from src.ai_asr_ui.domain.models import RecordingState

        win = AIAsrUIWindow()
        win._metrics = win._compute_layout_metrics(720, 520)
        win._init_asr_controller()

        self.assertFalse(win._switch_on)
        self.assertEqual(win._lang_source, "en")
        self.assertEqual(win._lang_target, "es")

        with patch("dearpygui.dearpygui.does_item_exist", return_value=False):
            # Mic click while switch OFF must not start recording
            win.on_asr_mic_clicked()
            self.assertEqual(win._asr_service.state, RecordingState.IDLE)

            # Toggle switch ON. Arming runs on a worker thread: the switch
            # flips optimistically and the service catches up once armed.
            win.on_asr_switch_clicked()
            self.assertTrue(win._switch_on)
            deadline = time.monotonic() + 5.0
            while win._asr_arming and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertTrue(win._asr_service.mic_enabled)

            # Swap language
            win.on_asr_lang_swap_clicked()
            self.assertEqual(win._lang_source, "es")
            self.assertEqual(win._lang_target, "en")
            self.assertEqual(win._asr_service.active_language, "es")

            # Mic click while switch ON starts recording (on a worker thread —
            # the click handler never blocks). Streaming is stubbed out so
            # this stays a deterministic, offline test of the batch path (the
            # live streaming path is covered by the end-to-end checks).
            with patch.object(win._asr_service._capture, "start") as mock_start, \
                 patch.object(win._asr_service, "_try_open_stream", return_value=None):
                win.on_asr_mic_clicked()
                deadline = time.monotonic() + 5.0
                while getattr(win, "_asr_starting", False) and time.monotonic() < deadline:
                    time.sleep(0.01)
                mock_start.assert_called_once()
                self.assertEqual(win._asr_service.state, RecordingState.RECORDING)
            win._asr_shutdown()

    def test_asr_manual_input_and_clear(self):
        from src.ai_asr_ui.ui.window import AIAsrUIWindow
        win = AIAsrUIWindow()
        win._metrics = win._compute_layout_metrics(720, 520)
        win._init_asr_controller()

        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.set_value") as mock_set_val, \
             patch("dearpygui.dearpygui.configure_item"), \
             patch("dearpygui.dearpygui.hide_item") as mock_hide, \
             patch("dearpygui.dearpygui.show_item") as mock_show:
            win.on_asr_input_changed("asr_transcript_view", "Hola mundo")
            mock_hide.assert_any_call("asr_left_placeholder")
            mock_show.assert_any_call("btn_asr_clear")
            mock_set_val.assert_any_call("asr_char_counter", "10 / 8000")

            win.on_asr_clear_clicked()
            mock_set_val.assert_any_call("asr_transcript_view", "")
            mock_set_val.assert_any_call("asr_char_counter", "0 / 8000")
            mock_show.assert_any_call("asr_left_placeholder")
            mock_hide.assert_any_call("btn_asr_clear")
        win._asr_shutdown()

    def test_text_wrap_word_boundaries_and_edit_mapping(self):
        from src.ai_asr_ui.textutils.text_wrap import apply_wrapped_edit, wrap_text_with_map

        measure = lambda s: float(len(s) * 10)
        raw = "Can you hear me now? It's perfect for me."
        wrapped, raw_map = wrap_text_with_map(raw, max_width=200.0, measure_fn=measure)
        lines = wrapped.split("\n")
        self.assertGreater(len(lines), 1)
        for line in lines:
            self.assertLessEqual(measure(line), 200.0)
        self.assertEqual(len(raw_map), len(wrapped) + 1)

        # Typing at the end projects cleanly back onto raw text (preserving spaces)
        edited_wrapped = wrapped + " Yes!"
        new_raw = apply_wrapped_edit(raw, wrapped, raw_map, edited_wrapped)
        self.assertEqual(new_raw, raw + " Yes!")

        # Unspaced long word wraps cleanly without dropping characters
        long_word = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
        w_long, m_long = wrap_text_with_map(long_word, max_width=80.0, measure_fn=measure)
        self.assertEqual(w_long.replace("\n", ""), long_word)
        for line in w_long.split("\n"):
            self.assertLessEqual(measure(line), 80.0)
        # Deleting a character after synthetic newline removes it from raw
        idx = w_long.index("\n") + 1
        edited_long = w_long[:idx] + w_long[idx + 1:]
        self.assertEqual(
            apply_wrapped_edit(long_word, w_long, m_long, edited_long),
            long_word[:idx - 1] + long_word[idx:],
        )

    def test_controller_wraps_transcript_and_rewraps_on_resize(self):
        from src.ai_asr_ui.domain.models import TranscriptResult
        from src.ai_asr_ui.ui.window import AIAsrUIWindow

        win = AIAsrUIWindow()
        win._metrics = win._compute_layout_metrics(720, 520)
        win._init_asr_controller()
        # Deterministic width measurement (10px per char)
        win._measure_transcript_width = lambda s: float(len(s) * 10)

        long_sentence = (
            "Hello world this is a fairly long transcription sentence that "
            "must wrap across multiple lines instead of overflowing."
        )
        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.set_value") as mock_set_val, \
             patch("dearpygui.dearpygui.configure_item"), \
             patch("dearpygui.dearpygui.hide_item"), \
             patch("dearpygui.dearpygui.show_item"):
            win._on_transcript_event(
                TranscriptResult(text=long_sentence, language="en", elapsed_ms=100, audio_seconds=2.0)
            )
            narrow_wrapped = win._transcript_wrapped_text
            self.assertGreater(len(narrow_wrapped.split("\n")), 1)
            self.assertEqual(win._transcript_raw_text, long_sentence)

            # Widening window metrics re-flows wrapped text to fewer lines
            win._metrics = win._compute_layout_metrics(1400, 700)
            win._rewrap_transcript_for_current_width()
            wide_wrapped = win._transcript_wrapped_text
            self.assertLess(len(wide_wrapped.split("\n")), len(narrow_wrapped.split("\n")))
            mock_set_val.assert_any_call("asr_transcript_view", wide_wrapped)

            # Translation pane toggles visibility cleanly
            win.set_translation_text("Hola mundo traducido")
            mock_set_val.assert_any_call("asr_translation_view", "Hola mundo traducido")
        win._asr_shutdown()

    def test_stream_transcript_uses_per_event_latency_and_recording_footer(self):
        from src.ai_asr_ui.domain.models import RecordingState, TranscriptResult
        from src.ai_asr_ui.services.transcription_service import (
            EVENT_ERROR,
            EVENT_STATE,
            EVENT_STREAM_TRANSCRIPT,
            StreamTranscriptText,
        )
        from src.ai_asr_ui.ui.window import AIAsrUIWindow

        win = AIAsrUIWindow()
        win._metrics = win._compute_layout_metrics(720, 520)
        win._init_asr_controller()
        win._measure_transcript_width = lambda s: float(len(s) * 10)

        # A background session finished later with 999 ms, but this event's
        # own latency metadata is 42 ms: the UI must show 42 ms, not 999 ms.
        win._asr_service._append_history_locked(
            TranscriptResult(text="older", language="en", elapsed_ms=999, audio_seconds=5.0)
        )
        win._asr_service._state = RecordingState.RECORDING
        events = [
            (EVENT_STATE, RecordingState.RECORDING),
            (
                EVENT_STREAM_TRANSCRIPT,
                StreamTranscriptText(
                    "Hola mundo", elapsed_ms=42, language="en", audio_seconds=1.0
                ),
            ),
            (EVENT_ERROR, "chunk timeout"),
        ]
        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.set_value") as mock_set_val, \
             patch("dearpygui.dearpygui.configure_item") as mock_config, \
             patch("dearpygui.dearpygui.hide_item"), \
             patch("dearpygui.dearpygui.show_item"), \
             patch.object(win._asr_service, "drain_events", return_value=events):
            win._asr_poll()
        self.assertEqual(win._transcript_raw_text, "Hola mundo")
        self.assertEqual(win._last_stream_elapsed_ms, 42)
        self.assertEqual(win._last_transcript_elapsed_ms, 42)
        mock_set_val.assert_any_call("asr_footer_latency", "Latency: 42 ms")
        footer_texts = [
            call.args[1]
            for call in mock_set_val.call_args_list
            if call.args and call.args[0] == "asr_footer_stream"
        ]
        self.assertEqual(
            footer_texts,
            [
                "Recording… click the mic to stop",
                "Recording… live transcript ready • 42 ms",
                "Recording… (chunk timeout)",
            ],
        )
        error_conf = [
            call
            for call in mock_config.call_args_list
            if call.args and call.args[0] == "asr_footer_stream"
        ]
        self.assertEqual(error_conf[-1].kwargs.get("color"), (210, 45, 45, 255))
        win._asr_shutdown()

    def test_stream_transcript_plain_str_falls_back_to_history(self):
        from src.ai_asr_ui.domain.models import RecordingState, TranscriptResult
        from src.ai_asr_ui.services.transcription_service import (
            EVENT_STREAM_TRANSCRIPT,
        )
        from src.ai_asr_ui.ui.window import AIAsrUIWindow

        win = AIAsrUIWindow()
        win._metrics = win._compute_layout_metrics(720, 520)
        win._init_asr_controller()
        win._measure_transcript_width = lambda s: float(len(s) * 10)
        win._asr_service._append_history_locked(
            TranscriptResult(text="abc", language="en", elapsed_ms=77, audio_seconds=1.0)
        )
        win._asr_service._state = RecordingState.IDLE
        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.set_value"), \
             patch("dearpygui.dearpygui.configure_item"), \
             patch("dearpygui.dearpygui.hide_item"), \
             patch("dearpygui.dearpygui.show_item"):
            win._on_stream_transcript("abc")
        self.assertEqual(win._last_stream_elapsed_ms, 77)
        self.assertEqual(win._transcript_raw_text, "abc")
        win._asr_shutdown()

    def test_stream_transcript_merges_chunk_boundary_overlap(self):
        from src.ai_asr_ui.ui.window import AIAsrUIWindow

        win = AIAsrUIWindow()
        win._metrics = win._compute_layout_metrics(720, 520)
        win._init_asr_controller()
        win._measure_transcript_width = lambda s: float(len(s) * 10)
        # The previous chunk ended with "mundo"; the new chunk re-emits it at
        # the boundary. The live append must merge the overlap, not duplicate.
        win._transcript_raw_text = "hola mundo"
        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.set_value"), \
             patch("dearpygui.dearpygui.configure_item"), \
             patch("dearpygui.dearpygui.hide_item"), \
             patch("dearpygui.dearpygui.show_item"):
            win._on_stream_transcript("mundo hoy")
        self.assertEqual(win._transcript_raw_text, "hola mundo hoy")
        win._asr_shutdown()

    def test_stream_transcript_keeps_non_overlapping_append(self):
        from src.ai_asr_ui.ui.window import AIAsrUIWindow

        win = AIAsrUIWindow()
        win._metrics = win._compute_layout_metrics(720, 520)
        win._init_asr_controller()
        win._measure_transcript_width = lambda s: float(len(s) * 10)
        win._transcript_raw_text = "hola"
        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.set_value"), \
             patch("dearpygui.dearpygui.configure_item"), \
             patch("dearpygui.dearpygui.hide_item"), \
             patch("dearpygui.dearpygui.show_item"):
            win._on_stream_transcript("mundo")
        self.assertEqual(win._transcript_raw_text, "hola mundo")
        win._asr_shutdown()

    def test_stream_reveal_types_text_gradually(self):
        from src.ai_asr_ui.ui.window import AIAsrUIWindow

        win = AIAsrUIWindow()
        win._metrics = win._compute_layout_metrics(720, 520)
        win._init_asr_controller()
        win._measure_transcript_width = lambda s: float(len(s) * 10)
        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.set_value"), \
             patch("dearpygui.dearpygui.configure_item"), \
             patch("dearpygui.dearpygui.hide_item"), \
             patch("dearpygui.dearpygui.show_item"):
            # A streaming append from empty starts the typewriter reveal.
            win._set_transcript_raw(
                "hola mundo", caret_raw=10, scroll_to_caret=True, animate=True
            )
            self.assertTrue(win._stream_reveal_active)
            self.assertEqual(win._stream_reveal_now, 0)
            self.assertEqual(
                win._stream_reveal_target, len(win._transcript_wrapped_text)
            )
            # Advancing frames reveals progressively until fully shown.
            for _ in range(1000):
                win._advance_stream_reveal()
                if not win._stream_reveal_active:
                    break
            self.assertFalse(win._stream_reveal_active)
            self.assertEqual(win._stream_reveal_now, win._stream_reveal_target)
            self.assertEqual(
                win._displayed_wrapped_len, len(win._transcript_wrapped_text)
            )
            # A subsequent non-append edit cancels the reveal and shows all.
            win._set_transcript_raw("editado", caret_raw=7, scroll_to_caret=True)
            self.assertFalse(win._stream_reveal_active)
            self.assertEqual(
                win._displayed_wrapped_len, len(win._transcript_wrapped_text)
            )
        win._asr_shutdown()

    def test_toggle_failure_reflects_actual_off_state_and_error_footer(self):
        from src.ai_asr_ui.ui.window import AIAsrUIWindow

        win = AIAsrUIWindow()
        win._metrics = win._compute_layout_metrics(720, 520)
        win._init_asr_controller()
        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.set_value") as mock_set_val, \
             patch("dearpygui.dearpygui.configure_item"), \
             patch.object(
                 win._asr_service._capture,
                 "arm",
                 side_effect=RuntimeError("no microphone"),
             ):
            win.on_asr_switch_clicked()
            # Optimistic UI: the switch flips on instantly while arming runs
            # on a worker thread; the failure is reflected when the next
            # render frame drains the service events.
            self.assertTrue(win._switch_on)
            mock_set_val.assert_any_call(
                "asr_footer_stream", "Enabling microphone…"
            )
            deadline = time.monotonic() + 5.0
            while win._asr_arming and time.monotonic() < deadline:
                time.sleep(0.01)
            self.assertFalse(win._asr_service.mic_enabled)
            # The failure events are queued for the render frame to drain.
            self.assertGreater(win._asr_service._events.qsize(), 0)
            win._asr_poll()
            self.assertFalse(win._switch_on)
            mock_set_val.assert_any_call("asr_footer_stream", "no microphone")
        win._asr_shutdown()

    def test_clear_resets_latency_and_footer_per_state(self):
        from src.ai_asr_ui.domain.models import RecordingState
        from src.ai_asr_ui.ui.window import AIAsrUIWindow

        win = AIAsrUIWindow()
        win._metrics = win._compute_layout_metrics(720, 520)
        win._init_asr_controller()
        win._measure_transcript_width = lambda s: float(len(s) * 10)
        win._transcript_raw_text = "hola"
        win._stream_had_utterance = True
        win._last_stream_elapsed_ms = 123
        win._last_transcript_elapsed_ms = 123
        win._asr_service._state = RecordingState.RECORDING
        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.set_value") as mock_set_val, \
             patch("dearpygui.dearpygui.configure_item"), \
             patch("dearpygui.dearpygui.hide_item"), \
             patch("dearpygui.dearpygui.show_item"):
            win.on_asr_clear_clicked()
            mock_set_val.assert_any_call(
                "asr_footer_stream", "Recording… click the mic to stop"
            )
            win._asr_service._state = RecordingState.IDLE
            win.on_asr_clear_clicked()
            mock_set_val.assert_any_call("asr_footer_stream", "Stream: Encrypted")
        self.assertEqual(win._last_stream_elapsed_ms, 0)
        self.assertEqual(win._last_transcript_elapsed_ms, 0)
        self.assertEqual(win._transcript_raw_text, "")
        win._asr_shutdown()

    def test_editor_typing_backspace_enter_selection_and_arrows(self):
        from src.ai_asr_ui.ui.window import AIAsrUIWindow

        win = AIAsrUIWindow()
        win._metrics = win._compute_layout_metrics(720, 520)
        win._init_asr_controller()
        win._measure_transcript_width = lambda s: float(len(s) * 10)

        with patch("dearpygui.dearpygui.does_item_exist", return_value=False):
            for ch in "Hello world":
                win.handle_editor_char(ch)
            self.assertEqual(win._transcript_raw_text, "Hello world")
            self.assertEqual(win._caret_raw, 11)

            # Backspace deletes 'd'
            win.handle_editor_key(0x08, shift=False, ctrl=False)
            self.assertEqual(win._transcript_raw_text, "Hello worl")

            # Left arrow + Delete
            win.handle_editor_key(0x25, shift=False, ctrl=False)
            win.handle_editor_key(0x2E, shift=False, ctrl=False)
            self.assertEqual(win._transcript_raw_text, "Hello wor")

            # Enter inserts newline
            win.handle_editor_key(0x0D, shift=False, ctrl=False)
            win.handle_editor_char("!")
            self.assertEqual(win._transcript_raw_text, "Hello wor\n!")

            # Ctrl+A selects all, Backspace clears all
            win.handle_editor_key(ord("A"), shift=False, ctrl=True)
            self.assertEqual(win._selection_range(), (0, 11))
            win.handle_editor_key(0x08, shift=False, ctrl=False)
            self.assertEqual(win._transcript_raw_text, "")
        win._asr_shutdown()


if __name__ == "__main__":
    unittest.main()
