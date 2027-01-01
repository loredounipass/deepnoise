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
        return RecordingState.IDLE

    @property
    def config(self):
        class _Cfg:
            max_transcript_chars = 8000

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


if __name__ == "__main__":
    unittest.main()