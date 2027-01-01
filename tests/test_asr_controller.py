"""Unit tests for the AI ASR controller's async microphone toggle behavior.

Verifies that clicking the capsule switch returns immediately (the slow
capture arm runs on a worker thread), that the switch flips optimistically,
and that EVENT_MIC_ENABLED / EVENT_ERROR events drained by _asr_poll
correct the visual state when the service accepts or rejects the toggle.
"""

import queue
import threading
import time
import unittest
from unittest.mock import patch

from src.ai_asr_ui.asr_constants import (
    _ASR_DOT_LIVE,
    _ASR_DOT_STANDBY,
    _WS_DOT_DOWN,
    _WS_DOT_OK,
)
from src.ai_asr_ui.controller.service import AsrServiceMixin
from src.ai_asr_ui.domain.models import RecordingState
from src.ai_asr_ui.services.transcription_service import (
    EVENT_ERROR,
    EVENT_MIC_ENABLED,
)


class _FakeService:
    """Minimal stand-in mirroring TranscriptionService's emit contract."""

    def __init__(self):
        self._events: "queue.Queue" = queue.Queue()
        self.mic_enabled = False
        self.set_calls = []
        self.arm_delay_s = 0.0
        self.arm_raises = False
        self.state_value = RecordingState.IDLE
        self.stream_queue_depth = 0
        self.stream_avg_request_s = 0.0
        self.transport_status_value = {"mode": "none", "ws_healthy": False}
        self.start_calls = 0
        self.stop_calls = 0
        self.start_delay = 0.0
        self.stop_delay = 0.0
        self.language = None

    def set_language(self, code):
        self.language = code

    def start_recording(self):
        self.start_calls += 1
        if self.start_delay:
            time.sleep(self.start_delay)

    def stop_recording(self):
        self.stop_calls += 1
        if self.stop_delay:
            time.sleep(self.stop_delay)

    def set_mic_enabled(self, enabled: bool):
        self.set_calls.append(bool(enabled))
        if self.arm_delay_s:
            time.sleep(self.arm_delay_s)
        if self.arm_raises:
            self.mic_enabled = False
            self._events.put((EVENT_MIC_ENABLED, False))
            self._events.put((EVENT_ERROR, "Microphone access is blocked."))
            return
        self.mic_enabled = bool(enabled)
        self._events.put((EVENT_MIC_ENABLED, bool(enabled)))

    def drain_events(self, limit: int = 32):
        drained = []
        for _ in range(limit):
            try:
                drained.append(self._events.get_nowait())
            except queue.Empty:
                break
        return drained

    @property
    def state(self):
        return self.state_value

    @property
    def transport_status(self):
        return self.transport_status_value

    @property
    def config(self):
        class _Cfg:
            max_transcript_chars = 8000
            stream_http_max_workers = 4

        return _Cfg()


class _Harness(AsrServiceMixin):
    """AsrServiceMixin plus stubs for the render-thread helpers it calls."""

    def __init__(self, service):
        self._asr_service = service
        self._switch_on = False
        self._asr_arming = False
        self._asr_last_error_text = ""
        self._lang_source = "en"
        self._lang_target = "es"
        self._pending_scroll_to_caret = False
        self._last_queue_depth = 0
        self._asr_starting = False
        self._asr_stopping = False
        self._last_badge_sig = None
        self._last_transport_mode = None
        self.footer_calls = []
        self.switch_renders = 0
        self.mic_renders = 0

    def _render_switch(self):
        self.switch_renders += 1

    def _render_mic_state(self):
        self.mic_renders += 1

    def _set_footer_status(self, text, color):
        self.footer_calls.append(text)

    def _render_counter(self, char_count):
        pass

    def _render_latency(self, elapsed_ms):
        pass

    def _render_language_buttons(self):
        pass

    def _poll_editor_mouse(self):
        pass

    def _drain_editor_input_queue(self):
        pass

    def _advance_stream_reveal(self):
        pass

    def _ensure_caret_visible(self):
        pass

    def _render_editor_caret_and_selection(self):
        pass


def _wait_until(predicate, timeout=3.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return bool(predicate())


class TestAsyncMicToggle(unittest.TestCase):
    def test_click_returns_immediately_and_flips_optimistically(self):
        service = _FakeService()
        service.arm_delay_s = 1.5  # simulate a slow capture arm
        ctrl = _Harness(service)

        started = time.monotonic()
        ctrl.on_asr_switch_clicked()
        elapsed = time.monotonic() - started

        self.assertLess(elapsed, 0.5, "click handler must not block on arming")
        self.assertTrue(ctrl._switch_on, "switch must flip on immediately")
        self.assertGreaterEqual(ctrl.switch_renders, 1, "switch must render at once")
        self.assertEqual(ctrl.footer_calls[-1], "Enabling microphone…")
        self.assertTrue(ctrl._asr_arming)

        # Second click while arming is ignored (no double-arm).
        ctrl.on_asr_switch_clicked()
        self.assertEqual(service.set_calls, [True])

        self.assertTrue(_wait_until(lambda: service.set_calls == [True]))
        self.assertTrue(_wait_until(lambda: ctrl._asr_arming is False))

        # Draining the confirmation event settles the footer.
        ctrl._asr_poll()
        self.assertTrue(ctrl._switch_on)
        self.assertEqual(
            ctrl.footer_calls[-1],
            "Microphone on — click the mic icon to record",
        )

    def test_failure_reverts_toggle_and_shows_error(self):
        service = _FakeService()
        service.arm_raises = True
        ctrl = _Harness(service)

        ctrl.on_asr_switch_clicked()
        self.assertTrue(ctrl._switch_on)

        self.assertTrue(_wait_until(lambda: not ctrl._asr_arming))
        ctrl._asr_poll()

        self.assertFalse(ctrl._switch_on, "switch must revert when arming fails")
        self.assertEqual(ctrl.footer_calls[-1], "Microphone access is blocked.")

    def test_disable_click_is_instant_and_reports_disabled(self):
        service = _FakeService()
        ctrl = _Harness(service)
        ctrl._switch_on = True

        ctrl.on_asr_switch_clicked()

        self.assertFalse(ctrl._switch_on)
        self.assertEqual(service.set_calls, [False])
        self.assertEqual(ctrl.footer_calls[-1], "Microphone disabled")

        self.assertTrue(_wait_until(lambda: not ctrl._asr_arming))
        ctrl._asr_poll()
        self.assertFalse(ctrl._switch_on)


class TestStreamBacklogFooter(unittest.TestCase):
    """The footer reports an honest queue readout while the backlog builds."""

    def _make(self):
        service = _FakeService()
        service.state_value = RecordingState.RECORDING
        ctrl = _Harness(service)
        return service, ctrl

    def test_footer_reports_queue_and_catch_up_estimate(self):
        service, ctrl = self._make()
        service.stream_queue_depth = 3
        service.stream_avg_request_s = 25.0
        ctrl._asr_poll()
        self.assertIn("3 chunks in queue", ctrl.footer_calls[-1])
        # 3 chunks * 25 s / 4 workers = 18.75 s -> "~19s"
        self.assertIn("~19s to catch up", ctrl.footer_calls[-1])

    def test_footer_ignores_single_chunk(self):
        service, ctrl = self._make()
        service.stream_queue_depth = 1
        ctrl._asr_poll()
        self.assertEqual(ctrl.footer_calls, [])

    def test_footer_without_latency_sample_omits_estimate(self):
        service, ctrl = self._make()
        service.stream_queue_depth = 2
        service.stream_avg_request_s = 0.0
        ctrl._asr_poll()
        self.assertEqual(ctrl.footer_calls[-1], "Recording… 2 chunks in queue")

    def test_footer_only_updates_on_depth_change(self):
        service, ctrl = self._make()
        service.stream_queue_depth = 3
        service.stream_avg_request_s = 20.0
        ctrl._asr_poll()
        calls_after_first = len(ctrl.footer_calls)
        ctrl._asr_poll()  # same depth -> no new footer write
        self.assertEqual(len(ctrl.footer_calls), calls_after_first)

    def test_footer_resets_when_not_recording(self):
        service, ctrl = self._make()
        service.stream_queue_depth = 4
        ctrl._asr_poll()
        service.state_value = RecordingState.IDLE
        ctrl._asr_poll()
        self.assertEqual(ctrl._last_queue_depth, 0)


class TestMicClickNonBlocking(unittest.TestCase):
    """Clicking the mic must never block the render thread: starting stalls
    on the WS/HTTP connect (up to the 10 s timeout when the backend is
    unreachable) and batch stopping encodes the whole recording's WAV."""

    def _make(self, start_delay=0.0, stop_delay=0.0,
              state=RecordingState.IDLE, mic=True):
        service = _FakeService()
        service.state_value = state
        service.mic_enabled = mic
        service.start_delay = start_delay
        service.stop_delay = stop_delay
        ctrl = _Harness(service)
        return service, ctrl

    def test_start_is_non_blocking(self):
        service, ctrl = self._make(start_delay=0.4)
        t0 = time.monotonic()
        ctrl.on_asr_mic_clicked()
        elapsed = time.monotonic() - t0
        self.assertLess(
            elapsed, 0.2, "click handler must not wait for start_recording"
        )
        self.assertEqual(service.start_calls, 1)
        self.assertIn("Starting recording…", ctrl.footer_calls)
        self.assertTrue(_wait_until(lambda: not ctrl._asr_starting))

    def test_stop_is_non_blocking(self):
        service, ctrl = self._make(
            stop_delay=0.4, state=RecordingState.RECORDING
        )
        t0 = time.monotonic()
        ctrl.on_asr_mic_clicked()
        elapsed = time.monotonic() - t0
        self.assertLess(
            elapsed, 0.2, "click handler must not wait for stop_recording"
        )
        self.assertEqual(service.stop_calls, 1)
        self.assertIn("Stopping recording…", ctrl.footer_calls)
        self.assertTrue(_wait_until(lambda: not ctrl._asr_stopping))

    def test_double_click_while_starting_starts_once(self):
        service, ctrl = self._make(start_delay=0.3)
        ctrl.on_asr_mic_clicked()
        ctrl.on_asr_mic_clicked()
        ctrl.on_asr_mic_clicked()
        self.assertTrue(_wait_until(lambda: not ctrl._asr_starting))
        self.assertEqual(service.start_calls, 1)

    def test_double_click_while_stopping_stops_once(self):
        service, ctrl = self._make(
            stop_delay=0.3, state=RecordingState.RECORDING
        )
        ctrl.on_asr_mic_clicked()
        ctrl.on_asr_mic_clicked()
        self.assertTrue(_wait_until(lambda: not ctrl._asr_stopping))
        self.assertEqual(service.stop_calls, 1)

    def test_start_without_mic_shows_error(self):
        service, ctrl = self._make(mic=False)
        ctrl.on_asr_mic_clicked()
        self.assertEqual(
            ctrl.footer_calls[-1], "Enable the microphone toggle first"
        )
        self.assertEqual(service.start_calls, 0)


class TestLanguageButtonLock(unittest.TestCase):
    """Language changes are ignored while a recording/transcription session
    is active (the live session keeps its start-time language) and apply
    again once the service is idle. The lock lives in the click handlers, not
    in enabled=False, so the buttons keep their normal (un-shadowed) look."""

    def _make(self, state):
        service = _FakeService()
        service.state_value = state
        ctrl = _Harness(service)
        return service, ctrl

    def test_recording_ignores_language_change(self):
        service, ctrl = self._make(RecordingState.RECORDING)
        before = (ctrl._lang_source, ctrl._lang_target)
        ctrl.on_asr_lang_swap_clicked()
        ctrl.on_asr_lang_source_clicked()
        ctrl.on_asr_lang_target_clicked()
        self.assertEqual((ctrl._lang_source, ctrl._lang_target), before)
        self.assertIsNone(service.language)  # service never touched

    def test_transcribing_ignores_language_change(self):
        service, ctrl = self._make(RecordingState.TRANSCRIBING)
        before = (ctrl._lang_source, ctrl._lang_target)
        ctrl.on_asr_lang_swap_clicked()
        self.assertEqual((ctrl._lang_source, ctrl._lang_target), before)
        self.assertIsNone(service.language)

    def test_idle_applies_language_change(self):
        service, ctrl = self._make(RecordingState.IDLE)
        ctrl.on_asr_lang_swap_clicked()
        # en/es swapped -> source becomes es, target becomes en
        self.assertEqual(ctrl._lang_source, "es")
        self.assertEqual(ctrl._lang_target, "en")
        self.assertEqual(service.language, "es")

    def test_buttons_are_never_disabled(self):
        # Regression for the "black shadows" bug: the language buttons must
        # stay enabled=True in every state (the lock is callback-side only).
        for state in (
            RecordingState.IDLE,
            RecordingState.RECORDING,
            RecordingState.TRANSCRIBING,
        ):
            service, ctrl = self._make(state)
            with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
                 patch("dearpygui.dearpygui.configure_item") as mock_cfg:
                ctrl._render_language_buttons()
            for call in mock_cfg.call_args_list:
                self.assertNotIn("enabled", call.kwargs)


class TestMicHaloColors(unittest.TestCase):
    """The mic halo is the click-to-STOP cue: RECORDING must read as a
    vivid red ring, not a washed-out tint, and stay clearly distinct from
    the amber TRANSCRIBING state."""

    def _halo_fill(self, switch_on, state):
        from src.ai_asr_ui.controller.view import AsrViewMixin

        service = _FakeService()
        service.state_value = state
        ctrl = _Harness(service)
        ctrl._switch_on = switch_on
        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.configure_item") as mock_cfg:
            AsrViewMixin._render_mic_state(ctrl)
        calls = [
            c for c in mock_cfg.call_args_list
            if c.args and c.args[0] == "asr_mic_halo"
        ]
        self.assertTrue(calls, "asr_mic_halo must be configured")
        return calls[-1].kwargs["fill"]

    def test_recording_halo_is_vivid_red(self):
        r, g, b, a = self._halo_fill(True, RecordingState.RECORDING)
        # Clearly red: dominant red channel, little green/blue, and opaque
        # enough to read on the light silver capsule.
        self.assertGreater(r, 180)
        self.assertLess(g, 90)
        self.assertLess(b, 90)
        self.assertGreater(a, 150)

    def test_transcribing_halo_is_amber_and_distinct_from_recording(self):
        recording = self._halo_fill(True, RecordingState.RECORDING)
        transcribing = self._halo_fill(True, RecordingState.TRANSCRIBING)
        self.assertNotEqual(recording, transcribing)
        r, g, b, _a = transcribing
        self.assertGreater(r, g)  # red-dominant...
        self.assertGreater(g, b)  # ...over green over blue = amber/orange

    def test_idle_halo_is_blue(self):
        r, g, b, _a = self._halo_fill(True, RecordingState.IDLE)
        self.assertGreater(b, r)
        self.assertGreater(b, g)

    def test_switch_off_halo_is_disabled(self):
        from src.ai_asr_ui.asr_constants import _HALO_DISABLED

        fill = self._halo_fill(False, RecordingState.RECORDING)
        self.assertEqual(fill, _HALO_DISABLED)


class TestTransportBadges(unittest.TestCase):
    """The title-bar ASR/WS badges mirror the active transport status."""

    def _make(self, mode="none", ws_healthy=False, recording=False):
        service = _FakeService()
        service.state_value = (
            RecordingState.RECORDING if recording else RecordingState.IDLE
        )
        service.transport_status_value = {"mode": mode, "ws_healthy": ws_healthy}
        ctrl = _Harness(service)
        ctrl._dpg_context_ready = True
        return service, ctrl

    def test_badges_skipped_without_dpg_context(self):
        service, ctrl = self._make(mode="ws", ws_healthy=True, recording=True)
        ctrl._dpg_context_ready = False
        with patch("dearpygui.dearpygui.configure_item") as mock_cfg:
            ctrl._sync_transport_badges()
        mock_cfg.assert_not_called()

    def test_idle_shows_standby_and_ws_ok(self):
        service, ctrl = self._make(mode="none", ws_healthy=True)
        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.configure_item") as mock_cfg:
            ctrl._sync_transport_badges()
        mock_cfg.assert_any_call(
            "asr_ready_pill_dot", fill=_ASR_DOT_STANDBY, color=_ASR_DOT_STANDBY
        )
        mock_cfg.assert_any_call("asr_ws_pill_dot", fill=_WS_DOT_OK, color=_WS_DOT_OK)
        mock_cfg.assert_any_call("asr_ready_text", label="ASR Ready")

    def test_recording_on_ws_shows_live(self):
        service, ctrl = self._make(mode="ws", ws_healthy=True, recording=True)
        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.configure_item") as mock_cfg:
            ctrl._sync_transport_badges()
        mock_cfg.assert_any_call(
            "asr_ready_pill_dot", fill=_ASR_DOT_LIVE, color=_ASR_DOT_LIVE
        )
        mock_cfg.assert_any_call("asr_ready_text", label="ASR Live")

    def test_recording_on_http_shows_fallback_and_red_ws(self):
        service, ctrl = self._make(mode="http", ws_healthy=False, recording=True)
        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.configure_item") as mock_cfg:
            ctrl._sync_transport_badges()
        mock_cfg.assert_any_call(
            "asr_ready_pill_dot", fill=_ASR_DOT_STANDBY, color=_ASR_DOT_STANDBY
        )
        mock_cfg.assert_any_call(
            "asr_ready_text", label="ASR HTTP"
        )
        mock_cfg.assert_any_call(
            "asr_ws_pill_dot", fill=_WS_DOT_DOWN, color=_WS_DOT_DOWN
        )

    def test_ws_lost_transition_announces_footer(self):
        service, ctrl = self._make(mode="http", ws_healthy=False, recording=True)
        ctrl._last_transport_mode = "ws"  # previous frame was streaming on WS
        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.configure_item"):
            ctrl._sync_transport_badges()
        self.assertIn(
            "WS connection lost — streaming via HTTP backup", ctrl.footer_calls
        )

    def test_ws_recovered_transition_announces_footer(self):
        service, ctrl = self._make(mode="ws", ws_healthy=True, recording=True)
        ctrl._last_transport_mode = "http"
        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.configure_item"):
            ctrl._sync_transport_badges()
        self.assertIn(
            "WS recovered — live streaming restored", ctrl.footer_calls
        )

    def test_no_redundant_updates_for_same_state(self):
        service, ctrl = self._make(mode="ws", ws_healthy=True, recording=True)
        with patch("dearpygui.dearpygui.does_item_exist", return_value=True), \
             patch("dearpygui.dearpygui.configure_item") as mock_cfg:
            ctrl._sync_transport_badges()
            count_after_first = mock_cfg.call_count
            self.assertGreater(count_after_first, 0)
            ctrl._sync_transport_badges()  # identical signature → no new writes
            self.assertEqual(mock_cfg.call_count, count_after_first)


if __name__ == "__main__":
    unittest.main()