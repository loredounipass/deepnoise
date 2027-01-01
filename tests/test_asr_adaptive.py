"""Unit tests for backend-speed-adaptive live streaming.

Covers the real-time-factor (RTF) model learned by the stream transports
(HTTP and WebSocket), the adaptive chunk-interval suggestion bands, the
WebSocket in-flight cap, and the service/session wiring that applies the
suggestion to the AudioSegmenter mid-recording.
"""

import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import websocket as _websocket_module

from src.ai_asr_ui.config import AsrServiceConfig
from src.ai_asr_ui.domain.models import RecordingState, TranscriptResult
from src.ai_asr_ui.services.transcription_service import TranscriptionService
from src.ai_asr_ui.transport.adaptive import suggest_chunk_interval_s
from src.ai_asr_ui.transport.http_stream import HttpChunkStreamClient
from src.ai_asr_ui.transport.ws_stream import AsrStreamClient


def _wait_until(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return bool(predicate())


class _FakeWebSocket:
    """In-memory websocket-client double for the WS adaptation tests."""

    def __init__(self):
        self.sent = []
        self.connected = True
        self.closed = False
        self._lock = threading.Lock()

    def settimeout(self, timeout):
        pass

    def send(self, data, opcode=None):
        with self._lock:
            if not self.connected:
                raise RuntimeError("socket closed")
            self.sent.append((opcode, data))

    def recv(self):
        time.sleep(0.01)
        raise _websocket_module.WebSocketTimeoutException()

    def close(self):
        self.connected = False
        self.closed = True

    def binary_sends(self):
        return [
            data for _, data in list(self.sent)
            if isinstance(data, (bytes, bytearray))
        ]


class TestRtfObservation(unittest.TestCase):
    """The client must learn the backend's real-time factor from real requests."""

    def test_successful_request_observes_rtf(self):
        cfg = AsrServiceConfig(
            stream_transport="http",
            stream_http_max_workers=1,
            stream_finalize_timeout_s=5.0,
        )
        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = lambda **kw: TranscriptResult(
            text="hola",
            language="es",
            elapsed_ms=100,
            audio_seconds=float(kw.get("audio_seconds") or 0.0),
        )

        client = HttpChunkStreamClient(config=cfg, asr_client=mock_asr)
        client.connect("en")
        try:
            # 0.1 s of 16 kHz mono int16 audio.
            self.assertTrue(client.send_chunk(b"\x01\x00" * 1600))
            client.request_stop()
            self.assertTrue(client.wait_for_done(timeout=3.0))
            self.assertGreaterEqual(client._rtf.samples, 1)
            self.assertGreater(client.backend_rtf_s, 0.0)
            self.assertGreater(client.avg_request_latency_s, 0.0)
        finally:
            client.close()

    def test_rtf_resets_on_reconnect(self):
        cfg = AsrServiceConfig(stream_transport="http", stream_http_max_workers=1)
        client = HttpChunkStreamClient(config=cfg, asr_client=MagicMock())
        client._rtf.observe(2.0)
        client._rtf.observe(2.0)
        self.assertEqual(client.backend_rtf_s, 2.0)
        client.connect("en")
        self.assertEqual(client.backend_rtf_s, 0.0)
        client.close()


class TestSuggestedChunkInterval(unittest.TestCase):
    """Interval suggestion bands keyed on the learned RTF."""

    def _client(self, **overrides):
        cfg = AsrServiceConfig(
            stream_transport="http",
            stream_http_max_workers=2,
            **overrides,
        )
        return HttpChunkStreamClient(config=cfg, asr_client=MagicMock())

    def test_no_suggestion_before_enough_samples(self):
        client = self._client()
        try:
            client._rtf.observe(2.5)
            client._rtf.observe(2.5)
            self.assertIsNone(client.suggested_chunk_interval_s)
        finally:
            client.close()

    def test_slow_backend_suggests_longer_chunks(self):
        client = self._client()
        try:
            for _ in range(4):
                client._rtf.observe(2.5)
            # RTF 2.5 > 1.3 -> base * 1.6 = 16 s (under the 24 s batch cap)
            self.assertEqual(client.suggested_chunk_interval_s, 16.0)
        finally:
            client.close()

    def test_fast_backend_suggests_shorter_chunks(self):
        client = self._client()
        try:
            for _ in range(4):
                client._rtf.observe(0.2)
            # RTF <= 0.35 -> base * 0.4 = 4 s
            self.assertEqual(client.suggested_chunk_interval_s, 4.0)
        finally:
            client.close()

    def test_healthy_backend_keeps_configured_interval(self):
        client = self._client()
        try:
            for _ in range(4):
                client._rtf.observe(1.0)
            self.assertIsNone(client.suggested_chunk_interval_s)
        finally:
            client.close()

    def test_slow_suggestion_capped_by_batch_window(self):
        client = self._client(stream_batch_max_seconds=12.0)
        try:
            for _ in range(4):
                client._rtf.observe(3.0)
            # min(10 * 1.6, 12) = 12
            self.assertEqual(client.suggested_chunk_interval_s, 12.0)
        finally:
            client.close()

    def test_fast_suggestion_floored_at_two_seconds(self):
        client = self._client(stream_chunk_interval_s=3.0)
        try:
            for _ in range(4):
                client._rtf.observe(0.1)
            # max(2.0, 3.0 * 0.4 = 1.2) = 2.0
            self.assertEqual(client.suggested_chunk_interval_s, 2.0)
        finally:
            client.close()


class TestSessionIntervalWiring(unittest.TestCase):
    """The session pump applies the stream's suggestion to the segmenter."""

    def _service(self):
        cfg = AsrServiceConfig(stream_transport="http")
        service = TranscriptionService(asr_client=MagicMock(), config=cfg)
        service._capture = MagicMock()
        return service

    def test_applies_suggestion_to_segmenter(self):
        service = self._service()
        seg = SimpleNamespace(chunk_interval_s=10.0)
        stream = SimpleNamespace(
            suggested_chunk_interval_s=16.0,
            backend_rtf_s=2.5,
        )
        service._apply_stream_interval_suggestion(stream, seg)
        self.assertEqual(seg.chunk_interval_s, 16.0)

    def test_no_suggestion_leaves_interval_alone(self):
        service = self._service()
        seg = SimpleNamespace(chunk_interval_s=10.0)
        stream = SimpleNamespace(suggested_chunk_interval_s=None)
        service._apply_stream_interval_suggestion(stream, seg)
        self.assertEqual(seg.chunk_interval_s, 10.0)

    def test_small_differences_are_ignored(self):
        service = self._service()
        seg = SimpleNamespace(chunk_interval_s=10.0)
        stream = SimpleNamespace(suggested_chunk_interval_s=10.3)
        service._apply_stream_interval_suggestion(stream, seg)
        self.assertEqual(seg.chunk_interval_s, 10.0)

    def test_missing_segmenter_is_safe(self):
        service = self._service()
        stream = SimpleNamespace(suggested_chunk_interval_s=16.0)
        service._apply_stream_interval_suggestion(stream, None)  # no raise


class TestBacklogProperties(unittest.TestCase):
    """Service exposes queue depth + latency for the UI backlog readout."""

    def _service(self):
        cfg = AsrServiceConfig(stream_transport="http")
        service = TranscriptionService(asr_client=MagicMock(), config=cfg)
        service._capture = MagicMock()
        return service

    def test_queue_depth_zero_without_stream(self):
        service = self._service()
        self.assertEqual(service.stream_queue_depth, 0)
        self.assertEqual(service.stream_avg_request_s, 0.0)

    def test_queue_depth_reflects_stream_client(self):
        service = self._service()
        fake_stream = SimpleNamespace(queued_chunks=5, avg_request_latency_s=24.0)
        service._stream = fake_stream
        self.assertEqual(service.stream_queue_depth, 5)
        self.assertEqual(service.stream_avg_request_s, 24.0)

    def test_queue_depth_tolerates_missing_attributes(self):
        service = self._service()
        service._stream = SimpleNamespace()
        self.assertEqual(service.stream_queue_depth, 0)
        self.assertEqual(service.stream_avg_request_s, 0.0)


class TestBandHelper(unittest.TestCase):
    """The shared band helper used by both transports."""

    def test_bands_relative_to_base(self):
        self.assertIsNone(suggest_chunk_interval_s(2.5, 2, 10.0, 24.0))  # <3 samples
        self.assertEqual(suggest_chunk_interval_s(2.5, 5, 10.0, 24.0), 16.0)
        self.assertEqual(suggest_chunk_interval_s(0.2, 5, 10.0, 24.0), 4.0)
        self.assertEqual(suggest_chunk_interval_s(0.5, 5, 10.0, 24.0), 6.0)
        self.assertIsNone(suggest_chunk_interval_s(1.0, 5, 10.0, 24.0))
        self.assertIsNone(suggest_chunk_interval_s(0.0, 5, 10.0, 24.0))


class TestWebSocketAdaptation(unittest.TestCase):
    """AsrStreamClient learns backend speed and exposes the same adaptation
    surface as HttpChunkStreamClient (RTF, interval suggestion, backlog)."""

    def _client(self, **overrides):
        cfg = AsrServiceConfig(
            stream_transport="ws",
            stream_connect_timeout_s=1.0,
            **overrides,
        )
        return AsrStreamClient(cfg)

    def test_default_transport_is_websocket(self):
        self.assertEqual(AsrServiceConfig().stream_transport, "ws")

    def test_suggested_interval_bands(self):
        client = self._client()
        try:
            for _ in range(20):
                client._rtf.observe(2.5)
            self.assertEqual(client.suggested_chunk_interval_s, 16.0)
            for _ in range(20):
                client._rtf.observe(0.2)
            self.assertEqual(client.suggested_chunk_interval_s, 4.0)
            for _ in range(20):
                client._rtf.observe(1.0)
            self.assertIsNone(client.suggested_chunk_interval_s)
        finally:
            client.close()

    def test_track_and_observe_round_trip(self):
        client = self._client()
        try:
            # 32000 bytes = 1.0 s of 16 kHz mono int16 audio.
            client._track_chunk_sent(b"\x01\x00" * 16000)
            self.assertEqual(client.queued_chunks, 1)
            self.assertEqual(len(client._inflight), 1)
            # Simulate a 2.5 s round-trip for that 1 s chunk.
            with client._lock:
                sent_at, audio_s, pcm = client._inflight[0]
                client._inflight[0] = (time.monotonic() - 2.5, audio_s, pcm)
            client._observe_chunk_result()
            self.assertEqual(len(client._inflight), 0)
            self.assertEqual(client.queued_chunks, 0)
            self.assertAlmostEqual(client.backend_rtf_s, 2.5, delta=0.2)
            self.assertAlmostEqual(client.avg_request_latency_s, 2.5, delta=0.2)
        finally:
            client.close()

    def test_observe_without_inflight_is_safe(self):
        client = self._client()
        try:
            client._observe_chunk_result()  # nothing sent: no crash, no sample
            self.assertEqual(client._rtf.samples, 0)
        finally:
            client.close()

    def test_sender_respects_inflight_cap(self):
        fake_ws = _FakeWebSocket()
        client = self._client(stream_max_queue_chunks=2)
        with patch(
            "src.ai_asr_ui.transport.ws_stream.websocket.create_connection",
            return_value=fake_ws,
        ):
            try:
                client.connect("en")
                for _ in range(3):
                    self.assertTrue(client.send_chunk(b"\x01\x00" * 1600))
                # The sender pushes 2 chunks (the cap); the 3rd waits.
                self.assertTrue(_wait_until(lambda: len(fake_ws.binary_sends()) == 2))
                # Let the sender settle: it holds the 3rd chunk while waiting
                # for a slot, so the counted backlog is the 2 in-flight chunks.
                time.sleep(0.2)
                self.assertEqual(len(fake_ws.binary_sends()), 2)  # cap held
                self.assertEqual(client.queued_chunks, 2)
                # One ack frees a slot -> the 3rd chunk goes out.
                client._observe_chunk_result()
                self.assertTrue(_wait_until(lambda: len(fake_ws.binary_sends()) == 3))
                # 2 still outstanding (the acked one was popped, the 3rd is
                # now tracked as in-flight).
                self.assertTrue(_wait_until(lambda: client.queued_chunks == 2))
            finally:
                client.close()

    def test_connect_resets_adaptation_state(self):
        fake_ws = _FakeWebSocket()
        client = self._client()
        client._rtf.observe(3.0)
        client._rtf.observe(3.0)
        client._rtf.observe(3.0)
        client._track_chunk_sent(b"\x01\x00" * 1600)
        with patch(
            "src.ai_asr_ui.transport.ws_stream.websocket.create_connection",
            return_value=fake_ws,
        ):
            try:
                client.connect("en")
                self.assertEqual(client._rtf.samples, 0)
                self.assertEqual(client.backend_rtf_s, 0.0)
                self.assertEqual(len(client._inflight), 0)
                self.assertEqual(client.queued_chunks, 0)
            finally:
                client.close()


if __name__ == "__main__":
    unittest.main()