"""Unit tests for the WebSocket → HTTP transport failover.

Covers FailoverStream's connect cascade (WS primary, HTTP backup), the
dead-link failover with unacked-chunk re-send, the stable-WS switch-back,
the WS client's take_unacked_chunks bookkeeping, and the service health
memory that skips the WS attempt after a recent failure.
"""

import threading
import time
import unittest
from unittest.mock import MagicMock, patch

from src.ai_asr_ui.config import AsrServiceConfig
from src.ai_asr_ui.services.transcription_service import TranscriptionService
from src.ai_asr_ui.services.transcription_service.failover_stream import (
    FailoverStream,
)
from src.ai_asr_ui.transport.ws_stream import AsrStreamClient, StreamConnectionError

FAILOVER_MODULE = "src.ai_asr_ui.services.transcription_service.failover_stream"


class _FakeTime:
    """Controllable monotonic clock for deterministic failover timing.

    ``sleep`` advances the virtual clock, so the background probe loop's
    deadlines resolve instantly (and deterministically) instead of blocking
    on a frozen timeline.
    """

    def __init__(self, start: float = 1000.0):
        self.t = float(start)

    def monotonic(self) -> float:
        return self.t

    def advance(self, dt: float) -> None:
        self.t += dt

    def sleep(self, dt: float) -> None:
        self.t += max(0.0, float(dt))


def _wait_until(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return bool(predicate())


class _FakeWSClient:
    """In-memory stand-in for AsrStreamClient."""

    instances = []

    def __init__(self, config=None, connect_fails=False, **kwargs):
        self.config = config
        self._connect_fails = connect_fails
        self.connected = False
        self.closed = False
        self.connect_calls = 0
        self.close_calls = 0
        self.queued = []
        self.take_result = []
        self.stop_requested = False
        self._done = threading.Event()
        self.segments_received = 0
        self.dropped_chunks = 0
        self.clean_finish = False
        self.last_error_code = None
        self.last_error_message = None
        self.backend_rtf_s = 0.0
        self.avg_request_latency_s = 0.0
        self.suggested_chunk_interval_s = None
        _FakeWSClient.instances.append(self)

    def connect(self, language):
        self.connect_calls += 1
        if self._connect_fails:
            raise StreamConnectionError("fake ws down")
        self.connected = True

    @property
    def is_connected(self):
        return self.connected and not self.closed

    def send_chunk(self, pcm):
        self.queued.append(bytes(pcm))
        return True

    @property
    def queued_chunks(self):
        return len(self.queued)

    def take_unacked_chunks(self):
        chunks = list(self.take_result)
        self.take_result = []
        return chunks

    def poll_events(self, limit=32):
        return []

    def request_stop(self):
        self.stop_requested = True

    def wait_for_done(self, timeout=None):
        return self._done.wait(0.05 if timeout is None else min(timeout, 0.05))

    @property
    def finished(self):
        return self._done.is_set()

    def finish_status(self):
        return "done" if self._done.is_set() else "disconnected"

    def transport_status(self):
        return {"mode": "ws", "ws_healthy": bool(self.is_connected)}

    def close(self):
        self.closed = True
        self.connected = False
        self.close_calls += 1
        self._done.set()


class _FakeHTTPClient:
    """In-memory stand-in for HttpChunkStreamClient."""

    instances = []

    def __init__(self, config=None, asr_client=None, **kwargs):
        self.config = config
        self.connected = False
        self.closed = False
        self.connect_calls = 0
        self.close_calls = 0
        self.queued = []
        self.stop_requested = False
        self._done = threading.Event()
        self.segments_received = 0
        self.dropped_chunks = 0
        self.clean_finish = False
        self.last_error_code = None
        self.last_error_message = None
        self.backend_rtf_s = 0.0
        self.avg_request_latency_s = 0.0
        self.suggested_chunk_interval_s = None
        _FakeHTTPClient.instances.append(self)

    def connect(self, language):
        self.connect_calls += 1
        self.connected = True

    @property
    def is_connected(self):
        return self.connected and not self.closed

    def send_chunk(self, pcm):
        self.queued.append(bytes(pcm))
        return True

    @property
    def queued_chunks(self):
        return len(self.queued)

    def poll_events(self, limit=32):
        return []

    def request_stop(self):
        self.stop_requested = True

    def wait_for_done(self, timeout=None):
        return self._done.wait(0.05 if timeout is None else min(timeout, 0.05))

    @property
    def finished(self):
        return self._done.is_set()

    def finish_status(self):
        return "done" if self._done.is_set() else "disconnected"

    def transport_status(self):
        return {"mode": "http", "ws_healthy": False}

    def close(self):
        self.closed = True
        self.connected = False
        self.close_calls += 1
        self._done.set()


class _FailoverTestCase(unittest.TestCase):
    """Base wiring: patched client factories + controllable clock."""

    def setUp(self):
        _FakeWSClient.instances = []
        _FakeHTTPClient.instances = []
        self.clock = _FakeTime()
        self.ws_fails = False

        def ws_factory(config=None, **kwargs):
            return _FakeWSClient(config=config, connect_fails=self.ws_fails)

        def http_factory(config=None, **kwargs):
            return _FakeHTTPClient(config=config, **kwargs)

        self._patches = [
            patch(f"{FAILOVER_MODULE}.AsrStreamClient", side_effect=ws_factory),
            patch(f"{FAILOVER_MODULE}.HttpChunkStreamClient", side_effect=http_factory),
            patch(f"{FAILOVER_MODULE}.time", self.clock),
        ]
        for p in self._patches:
            p.start()

    def tearDown(self):
        for p in self._patches:
            p.stop()

    def _cfg(self, **overrides):
        defaults = dict(
            stream_failover_dead_s=20.0,
            stream_failover_recover_stable_s=5.0,
            stream_failover_probe_s=0.5,
        )
        defaults.update(overrides)
        return AsrServiceConfig(**defaults)


class TestFailoverConnect(_FailoverTestCase):
    def test_ws_primary_connects(self):
        fs = FailoverStream(config=self._cfg())
        try:
            fs.connect("en")
            status = fs.transport_status()
            self.assertEqual(status["mode"], "ws")
            self.assertTrue(status["ws_healthy"])
            self.assertEqual(len(_FakeWSClient.instances), 1)
            self.assertEqual(len(_FakeHTTPClient.instances), 0)
        finally:
            fs.close()

    def test_ws_failure_falls_back_to_http_and_notifies(self):
        self.ws_fails = True
        down_calls = []
        fs = FailoverStream(
            config=self._cfg(),
            on_ws_down=lambda retry_after: down_calls.append(retry_after),
        )
        try:
            fs.connect("en")
            status = fs.transport_status()
            self.assertEqual(status["mode"], "http")
            self.assertFalse(status["ws_healthy"])
            self.assertEqual(down_calls, [30.0])  # stream_ws_retry_after_s default
            # The failed-at-start client is retired; the probe keeps trying
            # with fresh clients in the background.
            self.assertTrue(_FakeWSClient.instances[0].closed)
            self.assertTrue(_wait_until(lambda: len(_FakeWSClient.instances) >= 2))
        finally:
            fs.close()

    def test_suppressed_start_goes_http_and_probes(self):
        fs = FailoverStream(config=self._cfg(), ws_suppressed=True)
        try:
            fs.connect("en")
            self.assertEqual(fs.transport_status()["mode"], "http")
            self.assertEqual(len(_FakeHTTPClient.instances), 1)
            # The probe creates fresh clients until one connects; the
            # connected candidate publishes itself for _tick's switch-back.
            self.assertTrue(
                _wait_until(
                    lambda: any(
                        c.is_connected for c in _FakeWSClient.instances
                    )
                )
            )
        finally:
            fs.close()

    def test_suppressed_probe_retries_while_ws_down(self):
        self.ws_fails = True
        fs = FailoverStream(config=self._cfg(), ws_suppressed=True)
        try:
            fs.connect("en")
            self.assertEqual(fs.transport_status()["mode"], "http")
            # With the WS down, the probe keeps retrying with fresh clients.
            self.assertTrue(_wait_until(lambda: len(_FakeWSClient.instances) >= 3))
        finally:
            fs.close()


class TestFailoverSwitching(_FailoverTestCase):
    def test_failover_after_dead_threshold_resends_unacked(self):
        fs = FailoverStream(config=self._cfg())
        try:
            fs.connect("en")
            ws = _FakeWSClient.instances[0]
            ws.take_result = [b"A", b"B"]  # sent but never acked
            ws.connected = False  # link dies

            fs.poll_events()  # tick 1: link down, threshold not reached
            self.assertEqual(fs.transport_status()["mode"], "ws")

            self.clock.advance(21.0)
            fs.poll_events()  # tick 2: dead beyond threshold → failover
            self.assertEqual(fs.transport_status()["mode"], "http")

            http = _FakeHTTPClient.instances[0]
            self.assertEqual(http.queued, [b"A", b"B"])  # re-sent, spoken order
            # The dead WS client is retired completely: its sender must not
            # retry the in-hand chunk when the backend revives (that audio
            # was already re-sent over HTTP).
            self.assertTrue(ws.closed)

            # New chunks now flow to HTTP.
            fs.send_chunk(b"C")
            self.assertEqual(http.queued, [b"A", b"B", b"C"])
        finally:
            fs.close()

    def test_no_failover_before_threshold(self):
        fs = FailoverStream(config=self._cfg(stream_failover_dead_s=20.0))
        try:
            fs.connect("en")
            ws = _FakeWSClient.instances[0]
            ws.connected = False
            self.clock.advance(19.0)
            fs.poll_events()
            self.assertEqual(fs.transport_status()["mode"], "ws")
            self.assertEqual(len(_FakeHTTPClient.instances), 0)
        finally:
            fs.close()

    def _wait_for_published_ws(self):
        """Waits until the probe publishes a connected candidate WS."""
        self.assertTrue(
            _wait_until(
                lambda: any(c.is_connected for c in _FakeWSClient.instances)
            )
        )
        return _FakeWSClient.instances[-1]

    def test_recovery_switches_back_after_stable_window(self):
        self.ws_fails = True
        fs = FailoverStream(config=self._cfg(stream_failover_recover_stable_s=5.0))
        try:
            fs.connect("en")  # starts on HTTP (WS down at start)
            self.assertEqual(fs.transport_status()["mode"], "http")
            http = _FakeHTTPClient.instances[0]
            http.queued = [b"tail-1"]  # an in-flight batch on the backup

            # The backend recovers: the next probe attempt connects and the
            # candidate publishes itself; the 5s stability window must hold.
            self.ws_fails = False
            ws = self._wait_for_published_ws()
            fs.poll_events()
            self.assertEqual(fs.transport_status()["mode"], "http")  # not yet stable
            self.clock.advance(6.0)
            fs.poll_events()
            self.assertEqual(fs.transport_status()["mode"], "ws")  # switched back

            # The old HTTP transport is kept draining (not closed yet) while
            # its backlog is still outstanding.
            self.assertFalse(http.closed)
            self.assertEqual(http.queued, [b"tail-1"])
            # Simulate the backend finishing the backlog, then the tick reaps
            # the drained transport.
            http.queued = []
            self.clock.advance(0.1)
            fs.poll_events()
            self.assertTrue(http.closed)

            # New chunks flow to WS now.
            fs.send_chunk(b"D")
            self.assertEqual(ws.queued, [b"D"])
        finally:
            fs.close()

    def test_recovery_waits_for_stability(self):
        self.ws_fails = True
        fs = FailoverStream(config=self._cfg(stream_failover_recover_stable_s=5.0))
        try:
            fs.connect("en")
            self.ws_fails = False
            ws = self._wait_for_published_ws()
            fs.poll_events()  # starts the stability window
            self.clock.advance(3.0)  # less than the 5s window
            ws.connected = False  # drops again before the window ends
            fs.poll_events()
            self.assertEqual(fs.transport_status()["mode"], "http")
            # The dead candidate was retired and probing continues.
            self.assertTrue(ws.closed)
        finally:
            fs.close()

    def test_close_retires_probe_candidates(self):
        self.ws_fails = True
        fs = FailoverStream(config=self._cfg())
        try:
            fs.connect("en")
            self.ws_fails = False
            self._wait_for_published_ws()
            fs.close()
            # No candidate may survive close(): every client ends retired.
            self.assertTrue(
                _wait_until(
                    lambda: all(
                        c.closed or not c.is_connected
                        for c in _FakeWSClient.instances
                    )
                )
            )
        finally:
            fs.close()

    def test_stop_while_ws_dead_fails_over_and_forwards_stop(self):
        """Stop requested while the WS is dead must NOT hang the session:
        the dead link can never deliver the stop, so the failover has to
        rescue the tail onto HTTP AND forward the stop there so HTTP can
        finish. Without this the UI would sit in 'Transcribing…' until the
        finalize timeout (stream_finalize_timeout_s, default 900 s)."""
        fs = FailoverStream(config=self._cfg())
        try:
            fs.connect("en")
            ws = _FakeWSClient.instances[0]
            ws.take_result = [b"tail-1", b"tail-2"]  # unacked audio
            ws.connected = False
            fs.poll_events()  # tick 1: link-down recorded, under threshold
            self.assertEqual(fs.transport_status()["mode"], "ws")
            fs.request_stop()  # user hits stop while the link is dead
            self.clock.advance(60.0)  # well past stream_failover_dead_s
            fs.poll_events()  # tick 2: dead beyond threshold → rescue + stop

            self.assertEqual(fs.transport_status()["mode"], "http")
            http = _FakeHTTPClient.instances[0]
            # The unacked tail was rescued onto HTTP...
            self.assertEqual(http.queued, [b"tail-1", b"tail-2"])
            # ...and the stop was forwarded so HTTP can finish (no hang).
            self.assertTrue(http.stop_requested)
            # The dead WS client is retired.
            self.assertTrue(ws.closed)
        finally:
            fs.close()


class TestTakeUnackedChunks(unittest.TestCase):
    """The WS client hands a failover exactly the never-acked audio."""

    def test_takes_inflight_and_queued_and_in_hand(self):
        client = AsrStreamClient(AsrServiceConfig())
        client._inflight.append((1.0, 2.0, b"inflight-1"))
        client._inflight.append((2.0, 3.0, b"inflight-2"))
        client._pending_send = b"in-hand"
        client._send_queue.put(b"queued-1")
        client._send_queue.put(object())  # _STOP sentinel is skipped
        client._send_queue.put(b"queued-2")

        chunks = client.take_unacked_chunks()

        self.assertEqual(chunks, [b"inflight-1", b"inflight-2", b"in-hand", b"queued-1", b"queued-2"])
        self.assertEqual(len(client._inflight), 0)
        self.assertIsNone(client._pending_send)
        self.assertEqual(client._send_queue.qsize(), 0)
        client.close()


class TestServiceHealthMemory(unittest.TestCase):
    """The service skips the WS attempt after a recent failure."""

    def _service(self):
        service = TranscriptionService(
            asr_client=MagicMock(),
            config=AsrServiceConfig(stream_transport="ws"),
        )
        service._capture = MagicMock()
        return service

    def test_ws_down_memory_suppresses_next_attempt(self):
        service = self._service()
        self.assertEqual(service._ws_down_until, 0.0)
        service._note_ws_down(30.0)
        self.assertGreater(service._ws_down_until, time.monotonic())
        service._note_ws_up()
        self.assertEqual(service._ws_down_until, 0.0)

    def test_transport_status_default_without_stream(self):
        service = self._service()
        status = service.transport_status
        self.assertEqual(status["mode"], "none")
        # Idle with no recent WS failure: the badge stays green.
        self.assertTrue(status["ws_healthy"])
        # After a recorded WS failure, idle reports it until recovery.
        service._note_ws_down(30.0)
        self.assertFalse(service.transport_status["ws_healthy"])
        service._note_ws_up()
        self.assertTrue(service.transport_status["ws_healthy"])

    def test_transport_status_reflects_failover_stream(self):
        service = self._service()
        fake = MagicMock()
        fake.transport_status.return_value = {"mode": "http", "ws_healthy": False}
        service._stream = fake
        self.assertEqual(service.transport_status, {"mode": "http", "ws_healthy": False})


if __name__ == "__main__":
    unittest.main()