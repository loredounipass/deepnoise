"""Unit tests for the adaptive ASR transport layer.

Covers the adaptive timing primitives (:mod:`transport.adaptive`), the adaptive
per-request timeout + health probe on :class:`WhisperAsrClient`, and the HTTP
client robustness fixes (per-request timeout override, POST-safe redirects,
bounded/stalled-response timeouts).
"""

import http.server
import random
import socketserver
import threading
import time
import unittest
from unittest.mock import MagicMock

from src.ai_asr_ui.config import AsrServiceConfig
from src.ai_asr_ui.domain.models import AsrUnavailableError
from src.ai_asr_ui.transport.adaptive import BackoffPolicy, LatencyTracker
from src.ai_asr_ui.transport.errors import ConnectionFailure, TimeoutFailure
from src.ai_asr_ui.transport.http_client import HttpClient
from src.ai_asr_ui.transport.whisper_client import WhisperAsrClient


def _cfg(**overrides):
    base = dict(
        request_min_timeout_s=10.0,
        request_timeout_s=100.0,
        request_latency_safety=2.0,
        request_per_second_allowance=1.0,
        request_grace_s=5.0,
        request_latency_alpha=1.0,  # EWMA == last sample (deterministic)
    )
    base.update(overrides)
    return AsrServiceConfig(**base)


class _FakeHttp:
    """Records calls and replays scripted results for WhisperAsrClient tests."""

    def __init__(self):
        self.post_calls = []
        self.get_calls = []
        self.post_result = (200, {}, b"hola")
        self.post_error = None
        self.get_result = (200, b"ok")
        self.get_error = None

    def post_multipart(self, url, query=None, fields=None, file_field="audio_file",
                       filename="audio.wav", file_bytes=b"", file_content_type="audio/wav",
                       timeout_s=None):
        self.post_calls.append(
            {"url": url, "query": query, "file_bytes": file_bytes,
             "filename": filename, "timeout_s": timeout_s}
        )
        if self.post_error is not None:
            raise self.post_error
        return self.post_result

    def get(self, url, query=None, timeout_s=None):
        self.get_calls.append({"url": url, "timeout_s": timeout_s})
        if self.get_error is not None:
            raise self.get_error
        return self.get_result


class TestLatencyTracker(unittest.TestCase):
    def test_cold_start_uses_floor(self):
        t = LatencyTracker(alpha=1.0)
        self.assertEqual(t.predict_timeout(0.0, min_s=30.0, max_s=180.0), 30.0)
        self.assertEqual(t.predict_timeout(25.0, min_s=30.0, max_s=180.0), 30.0)

    def test_predict_scales_with_latency_and_audio(self):
        t = LatencyTracker(alpha=1.0)
        t.observe(20.0)
        # 20*2.5 + 10*2.0 + 15 = 50 + 20 + 15 = 85
        self.assertAlmostEqual(
            t.predict_timeout(10.0, min_s=10.0, max_s=180.0,
                              safety=2.5, per_second=2.0, grace_s=15.0),
            85.0,
        )

    def test_predict_is_clamped_to_bounds(self):
        # Ceiling clamp: a huge observed latency cannot exceed max_s.
        t = LatencyTracker(alpha=1.0)
        t.observe(200.0)
        self.assertEqual(t.predict_timeout(0.0, min_s=10.0, max_s=180.0), 180.0)
        # Floor clamp: with no grace/safety head-room, a tiny latency still
        # cannot go below min_s.
        t2 = LatencyTracker(alpha=1.0)
        t2.observe(0.5)
        self.assertEqual(
            t2.predict_timeout(
                0.0, min_s=10.0, max_s=180.0, safety=1.0, per_second=0.0, grace_s=0.0
            ),
            10.0,
        )

    def test_record_timeout_grows_estimate_from_cold(self):
        t = LatencyTracker(alpha=1.0)
        self.assertEqual(t.predict_timeout(0.0, min_s=10.0, max_s=180.0), 10.0)
        t.record_timeout(45.0)
        self.assertEqual(t.samples, 1)
        self.assertGreaterEqual(t.ewma_s, 45.0)
        # A timeout is a lower bound: the predicted deadline now exceeds it.
        self.assertGreater(
            t.predict_timeout(
                0.0, min_s=10.0, max_s=180.0, safety=2.0, per_second=0.0, grace_s=0.0
            ),
            45.0,
        )

    def test_observe_recovers_estimate_when_backend_gets_fast(self):
        t = LatencyTracker(alpha=0.5)
        t.record_timeout(60.0)
        high = t.ewma_s
        for _ in range(4):
            t.observe(10.0)
        # The backend recovered, so the adaptive deadline comes back down.
        self.assertLess(t.ewma_s, high)

    def test_reset_clears_state(self):
        t = LatencyTracker(alpha=1.0)
        t.observe(50.0)
        t.record_timeout(60.0)
        t.reset()
        self.assertEqual(t.samples, 0)
        self.assertEqual(t.ewma_s, 0.0)
        self.assertEqual(t.max_s, 0.0)

    def test_thread_safe_concurrent_observation(self):
        t = LatencyTracker(alpha=0.5)
        errors = []

        def worker():
            try:
                for i in range(200):
                    t.observe(0.01 * (i % 7 + 1))
                    t.predict_timeout(1.0, min_s=1.0, max_s=100.0)
            except Exception as err:  # pragma: no cover - must not happen
                errors.append(err)

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for th in threads:
            th.start()
        for th in threads:
            th.join()
        self.assertEqual(errors, [])
        self.assertEqual(t.samples, 8 * 200)


class TestBackoffPolicy(unittest.TestCase):
    def test_exponential_growth_and_cap_without_jitter(self):
        p = BackoffPolicy(base_s=1.0, cap_s=16.0, jitter=False)
        self.assertEqual([p.next_delay(i) for i in range(1, 7)],
                         [1.0, 2.0, 4.0, 8.0, 16.0, 16.0])

    def test_jitter_stays_within_equal_jitter_band(self):
        p = BackoffPolicy(base_s=2.0, cap_s=60.0, jitter=True,
                          rng=random.Random(1234))
        for attempt in range(1, 6):
            exp = min(60.0, 2.0 * (2 ** (attempt - 1)))
            for _ in range(50):
                d = p.next_delay(attempt)
                self.assertGreaterEqual(d, exp / 2.0 - 1e-9)
                self.assertLessEqual(d, exp + 1e-9)

    def test_amplification_grows_with_failures_and_resets_on_success(self):
        p = BackoffPolicy(base_s=1.0, cap_s=100.0, max_amplification=4.0, jitter=False)
        self.assertEqual(p.next_delay(1), 1.0)  # amp 1.0
        p.record_failure()
        p.record_failure()
        self.assertEqual(p.consecutive_failures, 2)
        # amp = 1 + 0.5*2 = 2.0 -> delay 2.0
        self.assertEqual(p.next_delay(1), 2.0)
        p.record_failure()
        p.record_failure()
        p.record_failure()
        p.record_failure()  # amp saturates at max_amplification=4.0
        self.assertEqual(p.next_delay(1), 4.0)
        p.record_success()
        self.assertEqual(p.consecutive_failures, 0)
        self.assertEqual(p.next_delay(1), 1.0)

    def test_injected_rng_is_deterministic(self):
        p1 = BackoffPolicy(base_s=1.0, cap_s=10.0, rng=random.Random(7))
        p2 = BackoffPolicy(base_s=1.0, cap_s=10.0, rng=random.Random(7))
        self.assertEqual([p1.next_delay(i) for i in range(1, 5)],
                         [p2.next_delay(i) for i in range(1, 5)])


class TestWhisperAsrClientAdaptive(unittest.TestCase):
    def test_cold_request_uses_minimum_timeout(self):
        http = _FakeHttp()
        client = WhisperAsrClient(http=http, config=_cfg())
        client.transcribe(b"wav", "en", audio_seconds=0.0)
        self.assertEqual(http.post_calls[0]["timeout_s"], 10.0)

    def test_timeout_adapts_to_observed_latency_and_clamps(self):
        http = _FakeHttp()
        client = WhisperAsrClient(http=http, config=_cfg())
        client.latency_tracker.observe(50.0)  # alpha=1.0 -> ewma=50
        client.transcribe(b"wav", "en", audio_seconds=0.0)
        # 50*2.0 + 0 + 5.0 = 105 -> clamped to ceiling 100
        self.assertEqual(http.post_calls[0]["timeout_s"], 100.0)

    def test_timeout_scales_with_audio_seconds(self):
        http = _FakeHttp()
        client = WhisperAsrClient(http=http, config=_cfg())
        client.latency_tracker.observe(20.0)
        client.transcribe(b"wav", "en", audio_seconds=10.0)
        # 20*2.0 + 10*1.0 + 5.0 = 55 (below ceiling)
        self.assertAlmostEqual(http.post_calls[0]["timeout_s"], 55.0)

    def test_timeout_failure_is_recorded_and_raised_as_unavailable(self):
        http = _FakeHttp()
        http.post_error = TimeoutFailure("slow backend")
        client = WhisperAsrClient(http=http, config=_cfg())
        with self.assertRaises(AsrUnavailableError):
            client.transcribe(b"wav", "en", audio_seconds=1.0)
        self.assertGreaterEqual(client.latency_tracker.samples, 1)

    def test_health_probe_success_and_failure(self):
        http = _FakeHttp()
        client = WhisperAsrClient(http=http, config=_cfg())
        self.assertTrue(client.health())
        http.get_result = (500, b"")
        self.assertFalse(client.health())
        http.get_error = ConnectionFailure("down")
        self.assertFalse(client.health())
        self.assertTrue(http.get_calls[0]["url"].endswith("/health"))


# ---------------------------------------------------------------------------
# Local HTTP server fixtures for redirect / timeout behaviour.
# ---------------------------------------------------------------------------


class _Handler(http.server.BaseHTTPRequestHandler):
    redirect_target = "/echo"
    # HTTP/1.1 keeps the connection alive between requests so the client's
    # keep-alive pool can be exercised against this server.
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # silence server logging
        pass

    def _read_body(self):
        length = int(self.headers.get("Content-Length", 0) or 0)
        return self.rfile.read(length) if length else b""

    def do_POST(self):
        body = self._read_body()
        if self.path.startswith("/redirect"):
            self.send_response(302)
            self.send_header("Location", self.redirect_target)
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path.startswith("/echo"):
            # Echo the raw request body back so the test can verify the upload
            # (including the file bytes) survived the redirect as a POST.
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path.startswith("/stall"):
            time.sleep(2.0)
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path.startswith("/close"):
            # Explicitly tells the client the connection will NOT be reused.
            self.send_response(200)
            self.send_header("Connection", "close")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def do_GET(self):
        if self.path.startswith("/health"):
            body = b"ok"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        # Reaching GET on an upload endpoint means the POST was downgraded.
        self.send_response(405)
        self.send_header("Content-Length", "0")
        self.end_headers()


class _ThreadingServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True
    # Counts accepted TCP connections (reset per test) so pooling tests can
    # prove that consecutive requests share ONE connection.
    client_sockets = []

    def process_request(self, request, client_address):
        self.accepts = getattr(self, "accepts", 0) + 1
        type(self).client_sockets.append(request)
        super().process_request(request, client_address)

    def handle_error(self, request, client_address):
        # Client-side timeouts / aborted keep-alive sockets are expected in
        # these tests; don't spam stderr with their tracebacks.
        pass


class TestHttpClientRobustness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = _ThreadingServer(("127.0.0.1", 0), _Handler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        # Close lingering keep-alive client sockets so handler threads unblock
        # and no ResourceWarnings leak out of the suite.
        for sock in getattr(cls.server, "client_sockets", []):
            try:
                sock.close()
            except Exception:
                pass
        cls.server.client_sockets = []
        cls.server.server_close()
        cls.thread.join(timeout=2.0)

    def test_per_request_timeout_overrides_instance_default(self):
        http = HttpClient(timeout_s=120.0)
        opener = MagicMock()
        resp = MagicMock()
        resp.status = 200
        resp.headers = {}
        # < chunk size -> the bounded reader takes one read then stops.
        resp.read.return_value = b"hello"
        cm = MagicMock()
        cm.__enter__.return_value = resp
        opener.open.return_value = cm
        http._opener = opener

        http.post_multipart("http://example.invalid/asr", timeout_s=7.5)
        _args, kwargs = opener.open.call_args
        self.assertEqual(kwargs.get("timeout"), 7.5)

        opener.open.reset_mock()
        http.post_multipart("http://example.invalid/asr")
        _args, kwargs = opener.open.call_args
        self.assertEqual(kwargs.get("timeout"), 120.0)

    def test_redirect_preserves_post_body(self):
        _Handler.redirect_target = "/echo"
        self.server.accepts = 0
        url = f"http://127.0.0.1:{self.port}/redirect"
        http = HttpClient(timeout_s=5.0)
        try:
            status, _headers, body = http.post_multipart(
                url, file_bytes=b"ABCDEFGH"
            )
            # A 30x that downgraded the POST to GET would hit do_GET (405) and
            # lose the audio; a 200 whose echoed body contains the file bytes
            # proves the multipart upload was preserved across the redirect.
            self.assertEqual(status, 200)
            self.assertIn(b"ABCDEFGH", body)
            # A same-host redirect must reuse the keep-alive connection
            # (exactly one TCP accept for both hops, no socket leak).
            self.assertEqual(self.server.accepts, 1)
        finally:
            http.close()

    def test_stalled_response_times_out(self):
        url = f"http://127.0.0.1:{self.port}/stall"
        http = HttpClient(timeout_s=0.4)
        try:
            start = time.monotonic()
            with self.assertRaises(TimeoutFailure):
                http.post_multipart(url, file_bytes=b"x")
            # Must give up around the timeout, not wait for the 2 s server stall.
            self.assertLess(time.monotonic() - start, 1.5)
        finally:
            http.close()

    def test_keep_alive_pool_reuses_connection_across_post_requests(self):
        # Two sequential uploads to one origin must share a SINGLE TCP
        # connection (no per-request handshake), and both bodies must arrive
        # intact through the pooled path.
        self.server.accepts = 0
        http = HttpClient(timeout_s=5.0)
        try:
            url = f"http://127.0.0.1:{self.port}/echo"
            status1, _h1, body1 = http.post_multipart(url, file_bytes=b"one")
            status2, _h2, body2 = http.post_multipart(url, file_bytes=b"two")
            self.assertEqual(status1, 200)
            self.assertEqual(status2, 200)
            self.assertIn(b"one", body1)
            self.assertIn(b"two", body2)
            self.assertEqual(self.server.accepts, 1)
            # The idle connection was returned to the pool.
            with http._pool_lock:
                pooled = sum(len(b) for b in http._pool.values())
            self.assertEqual(pooled, 1)
        finally:
            http.close()

    def test_get_reuses_pooled_connection(self):
        self.server.accepts = 0
        http = HttpClient(timeout_s=5.0)
        try:
            url = f"http://127.0.0.1:{self.port}/health"
            status1, body1 = http.get(url)
            status2, body2 = http.get(url)
            self.assertEqual((status1, body1), (200, b"ok"))
            self.assertEqual((status2, body2), (200, b"ok"))
            self.assertEqual(self.server.accepts, 1)
        finally:
            http.close()

    def test_will_close_response_is_not_pooled(self):
        # A server that says Connection: close must NOT leave the socket in
        # the pool (reusing it would corrupt the next request).
        http = HttpClient(timeout_s=5.0)
        try:
            url = f"http://127.0.0.1:{self.port}/close"
            status, _h, body = http.post_multipart(url, file_bytes=b"x")
            self.assertEqual(status, 200)
            self.assertIn(b"x", body)
            with http._pool_lock:
                pooled = sum(len(b) for b in http._pool.values())
            self.assertEqual(pooled, 0)
        finally:
            http.close()

    def test_pool_falls_back_to_urllib_when_host_unreachable(self):
        # The pooled path must fall back to urllib exactly once on a
        # connect-time failure (DNS), preserving the ConnectionFailure contract.
        http = HttpClient(timeout_s=2.0)
        try:
            with self.assertRaises(ConnectionFailure):
                http.post_multipart("http://example.invalid/asr", file_bytes=b"x")
            # GET uses the same safe fallback.
            with self.assertRaises(ConnectionFailure):
                http.get("http://example.invalid/health")
        finally:
            http.close()

    def test_stale_pooled_connection_falls_back_and_succeeds(self):
        # Simulate a stale idle connection (server closed it behind our back):
        # the pooled path must recover transparently via the fresh connection.
        self.server.accepts = 0
        http = HttpClient(timeout_s=5.0)
        try:
            url = f"http://127.0.0.1:{self.port}/echo"
            status, _h, _b = http.post_multipart(url, file_bytes=b"first")
            self.assertEqual(status, 200)
            self.assertEqual(self.server.accepts, 1)
            # Poison the pooled socket without removing it from the pool.
            with http._pool_lock:
                buckets = [list(b) for b in http._pool.values()]
            for bucket in buckets:
                for conn in bucket:
                    if conn.sock is not None:
                        conn.sock.close()
            status, _h, body = http.post_multipart(url, file_bytes=b"second")
            self.assertEqual(status, 200)
            self.assertIn(b"second", body)
            # Recovery either pooled a fresh connection or reused the server's
            # graceful close; the request itself succeeded (no audio lost).
            self.assertGreaterEqual(self.server.accepts, 2)
        finally:
            http.close()


if __name__ == "__main__":
    unittest.main()
