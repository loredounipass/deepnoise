"""Unit tests for AI ASR streaming transport, segmentation, capture, and state machine."""

import io
import itertools
import struct
import threading
import time
import unittest
import wave
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from src.ai_asr_ui.config import AsrServiceConfig
from src.ai_asr_ui.domain.models import (
    AsrError,
    AsrUnavailableError,
    EmptyTranscriptError,
    RecordingChunk,
    RecordingState,
    TranscriptResult,
)
from src.ai_asr_ui.services.audio_capture import CaptureError
from src.ai_asr_ui.services.audio_segmenter import (
    AudioSegmenter,
    StreamingResampler,
    downmix_to_mono,
    normalize_audio,
    pcm16_to_wav,
    resample_audio,
)
from src.ai_asr_ui.services.transcription_service import (
    EVENT_ERROR,
    EVENT_MIC_ENABLED,
    EVENT_STATE,
    EVENT_STREAM_TRANSCRIPT,
    EVENT_TRANSCRIPT,
    StreamTranscriptText,
    TranscriptionService,
)
from src.ai_asr_ui.textutils.transcript_quality import (
    StreamTranscriptSanitizer,
    sanitize_transcript_text,
)
from src.ai_asr_ui.transport.http_stream import HttpChunkStreamClient, _HealthBreaker
from src.ai_asr_ui.transport.ws_stream import AsrStreamClient


# ---------------------------------------------------------------------------
# Small test helpers
# ---------------------------------------------------------------------------


def _wav_frames(wav_bytes: bytes) -> bytes:
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        return wf.readframes(wf.getnframes())


def _modulated_tone(
    seconds: float,
    amp: float = 0.05,
    rate: int = 16000,
    mod_hz: float = 4.0,
    tone_hz: float = 440.0,
) -> np.ndarray:
    """AC speech-like signal: amplitude-modulated tone (never DC, never flat)."""
    n = int(round(seconds * rate))
    t = np.arange(n, dtype=np.float64) / float(rate)
    env = 0.55 + 0.45 * np.sin(2.0 * np.pi * mod_hz * t)
    return (amp * env * np.sin(2.0 * np.pi * tone_hz * t)).astype(np.float32)


def _feed_blocks(segmenter, audio: np.ndarray, block: int = 320) -> None:
    for i in range(0, audio.size, block):
        segmenter.feed(audio[i:i + block])


def _wait_until(predicate, timeout: float = 2.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return bool(predicate())


def _drain_until(service, predicate, timeout: float = 2.5):
    """Drains service events until ``predicate(events)`` is true (or timeout)."""
    events = []
    deadline = time.monotonic() + timeout
    while True:
        events.extend(service.drain_events())
        if predicate(events):
            return events
        if time.monotonic() >= deadline:
            return events
        time.sleep(0.005)


def _has_transcript(events, text=None):
    for kind, payload in events:
        if kind == EVENT_STREAM_TRANSCRIPT:
            if text is None or str(payload) == text:
                return True
    return False


class TestTranscriptQuality(unittest.TestCase):
    """Tests output-side Whisper hallucination / repetition-loop guards."""

    def test_sanitize_collapses_decoder_repetition_loops(self):
        self.assertEqual(
            sanitize_transcript_text("easy age, easy age, easy age..."),
            "easy age,",
        )
        self.assertEqual(sanitize_transcript_text("no no no no no"), "no")
        # Natural short repeats and doubled phrases inside a longer sentence
        # are deliberate speech, not decoder loops.
        self.assertEqual(sanitize_transcript_text("no, no"), "no, no")
        self.assertEqual(
            sanitize_transcript_text("muy bien, muy bien, me gusta"),
            "muy bien, muy bien, me gusta",
        )

    def test_sanitize_drops_stock_hallucinations_and_annotations(self):
        self.assertEqual(sanitize_transcript_text("¡Suscríbete al canal!"), "")
        self.assertEqual(sanitize_transcript_text("Thank you for watching."), "")
        self.assertEqual(sanitize_transcript_text("Thanks for watching!"), "")
        self.assertEqual(sanitize_transcript_text("abonnez vous a la chaine"), "")
        # Concatenated stock hallucinations are covered token by token.
        self.assertEqual(
            sanitize_transcript_text(
                "Suscríbete al canal Gracias por ver el video"
            ),
            "",
        )
        self.assertEqual(sanitize_transcript_text("[Music]"), "")
        self.assertEqual(sanitize_transcript_text("\u266a"), "")
        # Ordinary single words / real dictation survive.
        self.assertEqual(sanitize_transcript_text("gracias"), "gracias")
        self.assertEqual(sanitize_transcript_text("music"), "music")
        self.assertEqual(
            sanitize_transcript_text("This is a test."), "This is a test."
        )

    def test_stream_sanitizer_caps_identical_repeats_across_chunks(self):
        sanitizer = StreamTranscriptSanitizer()
        # A looping decoder repeats the same phrase chunk after chunk: allow a
        # couple of identical emissions, then suppress the rest.
        self.assertEqual(sanitizer.clean("easy age"), "easy age")
        self.assertEqual(sanitizer.clean("easy age"), "easy age")
        self.assertEqual(sanitizer.clean("easy age"), "")
        self.assertEqual(sanitizer.clean("easy age"), "")
        # A different transcript resets the repeat counter.
        self.assertEqual(sanitizer.clean("hello"), "hello")
        self.assertEqual(sanitizer.clean("hello"), "hello")
        self.assertEqual(sanitizer.clean("hello"), "")
        self.assertEqual(sanitizer.clean("world"), "world")
        # Stock hallucinations are always dropped.
        self.assertEqual(sanitizer.clean("¡Suscríbete al canal!"), "")

    def test_http_stream_suppresses_repeated_hallucination_chunks(self):
        cfg = AsrServiceConfig(
            stream_transport="http",
            stream_http_max_workers=5,
            stream_finalize_timeout_s=5.0,
        )
        client = MagicMock()
        client.transcribe.side_effect = lambda **kwargs: TranscriptResult(
            text="easy age",
            language="en",
            elapsed_ms=5,
            audio_seconds=1.0,
        )
        stream = HttpChunkStreamClient(config=cfg, asr_client=client)
        stream.connect("en")
        try:
            # One worker per chunk: no backlog coalescing, so each send is a
            # separate /asr request and the sanitizer sees all five outputs.
            chunk = b"\x00\x00" * 1600
            for _ in range(5):
                self.assertTrue(stream.send_chunk(chunk))
            stream.request_stop()
            self.assertTrue(stream.wait_for_done(timeout=5.0))
            events = stream.poll_events(limit=64)
            transcripts = [e for e in events if e.get("type") == "transcript"]
            self.assertEqual(len(transcripts), 2)
            self.assertEqual([e["text"] for e in transcripts], ["easy age", "easy age"])
        finally:
            stream.close()


class TestHttpChunkStreamClient(unittest.TestCase):
    """Tests ordered parallel HTTP chunk streaming and error/empty handling."""

    def test_emits_transcripts_in_spoken_order_despite_out_of_order_completion(self):
        cfg = AsrServiceConfig(
            stream_transport="http",
            stream_http_max_workers=2,
            stream_finalize_timeout_s=5.0,
        )

        def fake_transcribe(audio_bytes, language, audio_seconds=0.0, filename="x.wav"):
            if filename == "chunk_0.wav":
                time.sleep(0.08)
                return TranscriptResult("First sentence", language, 80, audio_seconds)
            return TranscriptResult("Second sentence", language, 10, audio_seconds)

        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = fake_transcribe

        client = HttpChunkStreamClient(config=cfg, asr_client=mock_asr)
        client.connect("en")
        self.assertTrue(client.send_chunk(b"\x01\x00" * 1600))
        self.assertTrue(client.send_chunk(b"\x02\x00" * 1600))
        client.request_stop()
        self.assertTrue(client.wait_for_done(timeout=3.0))
        self.assertEqual(client.finish_status(), "done")
        self.assertEqual(client.segments_received, 2)

        events = client.poll_events()
        texts = [ev["text"] for ev in events if ev.get("type") == "transcript"]
        self.assertEqual(texts, ["First sentence", "Second sentence"])
        self.assertEqual(events[-1]["type"], "done")
        client.close()

    def test_empty_transcript_chunk_is_skipped_cleanly(self):
        cfg = AsrServiceConfig(stream_transport="http", stream_http_max_workers=1)
        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = EmptyTranscriptError("silence")

        client = HttpChunkStreamClient(config=cfg, asr_client=mock_asr)
        client.connect("en")
        client.send_chunk(b"\x01\x00" * 1600)
        client.request_stop()
        self.assertTrue(client.wait_for_done(timeout=3.0))
        self.assertEqual(client.finish_status(), "done")
        self.assertEqual(client.segments_received, 0)
        client.close()

    def test_backlog_coalesces_without_dropping_audio_or_reordering(self):
        cfg = AsrServiceConfig(
            stream_transport="http",
            stream_http_max_workers=1,
            stream_finalize_timeout_s=3.0,
            stream_batch_max_seconds=24.0,
        )
        started = threading.Event()
        release = threading.Event()
        calls = []
        lock = threading.Lock()

        def fake_transcribe(audio_bytes, language, audio_seconds=0.0, filename="x.wav"):
            frames = _wav_frames(audio_bytes)
            with lock:
                calls.append((filename, audio_seconds, language, frames))
                idx = len(calls)
            if idx == 1:
                started.set()
                if not release.wait(3.0):
                    raise AssertionError("release gate timed out")
                return TranscriptResult("first", language, 5, audio_seconds)
            first_sample = struct.unpack("<h", frames[:2])[0]
            return TranscriptResult(f"tag{first_sample}", language, 7, audio_seconds)

        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = fake_transcribe
        client = HttpChunkStreamClient(config=cfg, asr_client=mock_asr)
        client.connect("en")
        chunks = [struct.pack("<h", v) * 1600 for v in (100, 200, 300)]

        self.assertTrue(client.send_chunk(chunks[0]))
        self.assertTrue(started.wait(1.5))
        self.assertTrue(client.send_chunk(chunks[1]))
        self.assertTrue(client.send_chunk(chunks[2]))
        release.set()
        client.request_stop()
        # Past end-of-capture, new chunks are refused rather than queued.
        self.assertFalse(client.send_chunk(chunks[0]))
        self.assertTrue(client.wait_for_done(timeout=3.0))
        self.assertEqual(client.finish_status(), "done")

        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0][0], "chunk_0.wav")
        self.assertEqual(calls[0][3], chunks[0])
        self.assertAlmostEqual(calls[0][1], 0.1, places=3)
        self.assertEqual(calls[0][2], "en")
        # Chunk 1 and 2 were queued while the only worker was busy, so they
        # were merged into one request instead of being dropped or doubled.
        self.assertEqual(calls[1][0], "chunk_1.wav")
        self.assertEqual(calls[1][3], chunks[1] + chunks[2])
        self.assertAlmostEqual(calls[1][1], 0.2, places=3)
        self.assertEqual(calls[1][2], "en")

        self.assertEqual(client.queued_chunks, 0)
        self.assertEqual(client.dropped_chunks, 0)
        self.assertEqual(client.segments_received, 2)
        events = client.poll_events()
        texts = [ev["text"] for ev in events if ev.get("type") == "transcript"]
        self.assertEqual(texts, ["first", "tag200"])
        self.assertEqual(events[-1]["type"], "done")
        client.close()

    def test_no_drops_with_parallel_workers_and_coalescing(self):
        cfg = AsrServiceConfig(
            stream_transport="http",
            stream_http_max_workers=2,
            stream_finalize_timeout_s=3.0,
            stream_batch_max_seconds=24.0,
        )

        def fake_transcribe(audio_bytes, language, audio_seconds=0.0, filename="x.wav"):
            time.sleep(0.01)
            frames = _wav_frames(audio_bytes)
            first = struct.unpack("<h", frames[:2])[0]
            return TranscriptResult(f"t{first}", language, 5, audio_seconds)

        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = fake_transcribe
        client = HttpChunkStreamClient(config=cfg, asr_client=mock_asr)
        client.connect("en")
        chunks = [struct.pack("<h", i + 1) * 1600 for i in range(12)]
        for chunk in chunks:
            self.assertTrue(client.send_chunk(chunk))
        client.request_stop()
        self.assertTrue(client.wait_for_done(timeout=3.0))
        self.assertEqual(client.finish_status(), "done")
        self.assertEqual(client.queued_chunks, 0)
        self.assertEqual(client.dropped_chunks, 0)

        # Reassemble every WAV delivered to the backend in batch sequence
        # order: it must equal every byte ever sent, with no drops/reorders.
        by_seq = {}
        for call in mock_asr.transcribe.call_args_list:
            kwargs = call.kwargs
            filename = kwargs["filename"]
            seq = int(filename.split("_")[1].split(".")[0])
            by_seq[seq] = _wav_frames(kwargs["audio_bytes"])
        self.assertEqual(sorted(by_seq), list(range(len(by_seq))))
        combined = b"".join(by_seq[i] for i in range(len(by_seq)))
        self.assertEqual(combined, b"".join(chunks))

        events = client.poll_events()
        transcripts = [ev for ev in events if ev.get("type") == "transcript"]
        self.assertEqual(len(transcripts), len(by_seq))
        self.assertEqual(events[-1]["type"], "done")
        self.assertEqual(client.segments_received, len(by_seq))
        client.close()

    def test_retries_transient_unavailable_then_succeeds(self):
        cfg = AsrServiceConfig(
            stream_transport="http",
            stream_http_max_workers=1,
            stream_chunk_retries=2,
            stream_finalize_timeout_s=2.0,
        )
        attempts = []

        def fake_transcribe(audio_bytes, language, audio_seconds=0.0, filename="x.wav"):
            attempts.append(filename)
            if len(attempts) <= 2:
                raise AsrUnavailableError("busy")
            return TranscriptResult("recovered", language, 9, audio_seconds)

        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = fake_transcribe
        client = HttpChunkStreamClient(config=cfg, asr_client=mock_asr)
        # Skip the real backoff sleep in the unit test.
        client._wait_or_close = lambda seconds, generation: None
        client.connect("en")
        client.send_chunk(b"\x01\x00" * 1600)
        client.request_stop()
        self.assertTrue(client.wait_for_done(timeout=3.0))
        self.assertEqual(len(attempts), 3)
        self.assertEqual(client.finish_status(), "done")
        self.assertEqual(client.clean_finish, True)
        self.assertEqual(client.segments_received, 1)
        events = client.poll_events()
        texts = [ev["text"] for ev in events if ev.get("type") == "transcript"]
        self.assertEqual(texts, ["recovered"])
        client.close()

    def test_all_retries_fail_reports_error_and_unclean_finish(self):
        cfg = AsrServiceConfig(
            stream_transport="http",
            stream_http_max_workers=1,
            stream_chunk_retries=2,
            stream_finalize_timeout_s=2.0,
        )
        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = AsrUnavailableError("backend down")
        client = HttpChunkStreamClient(config=cfg, asr_client=mock_asr)
        client._wait_or_close = lambda seconds, generation: None
        client.connect("en")
        client.send_chunk(b"\x01\x00" * 1600)
        client.request_stop()
        self.assertTrue(client.wait_for_done(timeout=3.0))
        self.assertEqual(mock_asr.transcribe.call_count, 3)
        self.assertEqual(client.finish_status(), "error")
        self.assertEqual(client.clean_finish, False)
        self.assertEqual(client.last_error_code, "asr_error")
        self.assertEqual(client.last_error_message, "backend down")
        self.assertEqual(client.segments_received, 0)
        events = client.poll_events()
        self.assertEqual([ev["type"] for ev in events], ["error", "done"])
        self.assertEqual(events[0]["code"], "asr_error")
        self.assertEqual(events[0]["message"], "backend down")
        client.close()

    def test_non_retryable_error_is_not_retried(self):
        cfg = AsrServiceConfig(
            stream_transport="http",
            stream_http_max_workers=1,
            stream_chunk_retries=3,
            stream_finalize_timeout_s=2.0,
        )
        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = AsrError("bad request")
        client = HttpChunkStreamClient(config=cfg, asr_client=mock_asr)
        client._wait_or_close = lambda seconds, generation: None
        client.connect("en")
        client.send_chunk(b"\x01\x00" * 1600)
        client.request_stop()
        self.assertTrue(client.wait_for_done(timeout=2.0))
        self.assertEqual(mock_asr.transcribe.call_count, 1)
        self.assertEqual(client.finish_status(), "error")
        events = client.poll_events()
        self.assertEqual([ev["type"] for ev in events], ["error", "done"])
        self.assertEqual(events[0]["message"], "bad request")
        client.close()

    def test_rejects_chunks_when_not_running_or_after_stop(self):
        cfg = AsrServiceConfig(stream_transport="http", stream_http_max_workers=1)
        mock_asr = MagicMock()
        client = HttpChunkStreamClient(config=cfg, asr_client=mock_asr)
        self.assertFalse(client.send_chunk(b"\x01\x00" * 1600))
        client.connect("en")
        self.assertFalse(client.send_chunk(b""))
        self.assertTrue(client.send_chunk(b"\x01\x00" * 1600))
        client.request_stop()
        self.assertFalse(client.send_chunk(b"\x02\x00" * 1600))
        self.assertTrue(client.wait_for_done(timeout=2.0))
        client.close()

    def test_close_and_reconnect_isolates_generations(self):
        cfg = AsrServiceConfig(
            stream_transport="http",
            stream_http_max_workers=2,
            stream_finalize_timeout_s=2.0,
        )
        started = threading.Event()
        release = threading.Event()
        seen_languages = []

        def fake_transcribe(audio_bytes, language, audio_seconds=0.0, filename="x.wav"):
            seen_languages.append(language)
            if language == "en":
                started.set()
                release.wait(2.0)
                return TranscriptResult("old-session", language, 1, audio_seconds)
            return TranscriptResult(f"new-{language}", language, 2, audio_seconds)

        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = fake_transcribe
        client = HttpChunkStreamClient(config=cfg, asr_client=mock_asr)
        client.connect("en")
        client.send_chunk(b"\x01\x00" * 1600)
        self.assertTrue(started.wait(1.5))
        client.close()
        self.assertTrue(client.wait_for_done(timeout=0.5))

        client.connect("es")
        self.assertTrue(client.is_connected)
        client.send_chunk(b"\x02\x00" * 1600)
        client.request_stop()
        self.assertTrue(client.wait_for_done(timeout=2.0))
        self.assertEqual(client.finish_status(), "done")
        self.assertEqual(client.segments_received, 1)
        texts = [ev["text"] for ev in client.poll_events() if ev.get("type") == "transcript"]
        self.assertEqual(texts, ["new-es"])

        # Let the abandoned old-generation request finish: it must not leak
        # events/counters into the new generation.
        release.set()
        time.sleep(0.08)
        self.assertEqual(client.segments_received, 1)
        self.assertEqual(client.last_error_code, None)
        self.assertEqual([ev for ev in client.poll_events() if ev.get("type") != "done"], [])
        client.close()


class _FakeClock:
    """Manually-advanceable clock for deterministic breaker cooldown tests."""

    def __init__(self, start: float = 0.0):
        self._t = float(start)
        self._lock = threading.Lock()

    def now(self) -> float:
        with self._lock:
            return self._t

    def advance(self, dt: float) -> None:
        with self._lock:
            self._t += float(dt)


class TestHttpStreamAdaptiveConcurrency(unittest.TestCase):
    """Adaptive parallel /asr workers: ramp down under backend pressure."""

    def test_desired_workers_scales_with_pressure_and_backlog(self):
        cfg = AsrServiceConfig(
            stream_http_max_workers=4,
            stream_slow_latency_s=30.0,
            request_latency_alpha=1.0,  # EWMA == last sample (deterministic)
        )
        client = HttpChunkStreamClient(config=cfg, asr_client=MagicMock())
        try:
            # No latency samples yet -> optimistic cold start at the full pool.
            self.assertEqual(client._compute_desired_workers(5), 4)
            self.assertEqual(client._compute_desired_workers(0), 4)
            # Healthy backend (EWMA 10s <= 30s) with a backlog -> full pool.
            client._pressure.observe(10.0)
            self.assertEqual(client._compute_desired_workers(5), 4)
            # Pressured backend (EWMA 60s > 30s) + backlog -> 4 * 30/60 = 2.
            client._pressure.observe(60.0)
            self.assertEqual(client._compute_desired_workers(5), 2)
            # Heavily pressured (EWMA 120s) -> floor of 1, never 0.
            client._pressure.observe(120.0)
            self.assertEqual(client._compute_desired_workers(5), 1)
            # A tiny backlog needs only one worker while pressured.
            client._pressure.observe(60.0)
            self.assertEqual(client._compute_desired_workers(1), 1)
            # No backlog -> the pool is available whenever work arrives.
            self.assertEqual(client._compute_desired_workers(0), 4)
        finally:
            client.close()

    def test_pressure_throttles_dispatch_without_dropping_audio(self):
        cfg = AsrServiceConfig(
            stream_transport="http",
            stream_http_max_workers=4,
            request_latency_alpha=1.0,
            stream_slow_latency_s=30.0,
            stream_finalize_timeout_s=5.0,
        )
        gate = threading.Event()
        lock = threading.Lock()
        started = [0]
        active = [0]
        max_active = [0]
        counter = itertools.count(1)

        def fake_transcribe(audio_bytes, language, audio_seconds=0.0, filename="x.wav"):
            with lock:
                started[0] += 1
                active[0] += 1
                max_active[0] = max(max_active[0], active[0])
            gate.wait(3.0)
            with lock:
                active[0] -= 1
            return TranscriptResult(f"seg-{next(counter)}", language, 5, audio_seconds)

        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = fake_transcribe
        client = HttpChunkStreamClient(config=cfg, asr_client=mock_asr)
        client.connect("en")
        chunks = [struct.pack("<h", i + 1) * 1600 for i in range(6)]
        try:
            # Pre-seed learned pressure: EWMA 60s > slow 30s -> desired = 4*30/60 = 2.
            client._pressure.observe(60.0)
            for chunk in chunks:
                self.assertTrue(client.send_chunk(chunk))
            # Only the throttled cap of workers may dispatch while the backend
            # is "slow"; the remaining chunks stay QUEUED (never dropped).
            self.assertTrue(_wait_until(lambda: started[0] == 2, timeout=2.0))
            with lock:
                self.assertEqual(max_active[0], 2)
            # Give the gated workers several re-check cycles: a third dispatch
            # must never happen while the pressure sample stands.
            self.assertFalse(_wait_until(lambda: started[0] > 2, timeout=0.15))
            gate.set()
            client.request_stop()
            self.assertTrue(client.wait_for_done(timeout=5.0))
            self.assertEqual(client.finish_status(), "done")
            self.assertEqual(client.dropped_chunks, 0)
            # Nothing dropped: reassemble every byte delivered to the backend
            # (in batch order) - it must equal every chunk ever sent.
            by_seq = {}
            for call in mock_asr.transcribe.call_args_list:
                kwargs = call.kwargs
                seq = int(kwargs["filename"].split("_")[1].split(".")[0])
                by_seq[seq] = _wav_frames(kwargs["audio_bytes"])
            self.assertEqual(sorted(by_seq), list(range(len(by_seq))))
            combined = b"".join(by_seq[i] for i in range(len(by_seq)))
            self.assertEqual(combined, b"".join(chunks))
            events = client.poll_events(limit=64)
            transcripts = [e for e in events if e.get("type") == "transcript"]
            self.assertEqual(len(transcripts), len(by_seq))
            self.assertEqual(events[-1]["type"], "done")
        finally:
            gate.set()
            client.close()

    def test_healthy_backend_uses_full_pool(self):
        cfg = AsrServiceConfig(
            stream_transport="http",
            stream_http_max_workers=4,
            request_latency_alpha=1.0,
            stream_slow_latency_s=30.0,
            stream_finalize_timeout_s=5.0,
        )
        gate = threading.Event()
        lock = threading.Lock()
        started = [0]

        def fake_transcribe(audio_bytes, language, audio_seconds=0.0, filename="x.wav"):
            with lock:
                started[0] += 1
            gate.wait(3.0)
            return TranscriptResult("ok", language, 5, audio_seconds)

        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = fake_transcribe
        client = HttpChunkStreamClient(config=cfg, asr_client=mock_asr)
        client.connect("en")
        chunks = [struct.pack("<h", i + 1) * 1600 for i in range(6)]
        try:
            # Healthy backend (EWMA 5s) with a backlog -> the full pool runs.
            client._pressure.observe(5.0)
            for chunk in chunks:
                self.assertTrue(client.send_chunk(chunk))
            self.assertTrue(_wait_until(lambda: started[0] == 4, timeout=2.0))
            gate.set()
            client.request_stop()
            self.assertTrue(client.wait_for_done(timeout=5.0))
            self.assertEqual(client.finish_status(), "done")
            self.assertEqual(client.dropped_chunks, 0)
            # All audio reached the backend exactly once (batches may be
            # coalesced under a full pool, so verify by reassembling bytes).
            by_seq = {}
            for call in mock_asr.transcribe.call_args_list:
                kwargs = call.kwargs
                seq = int(kwargs["filename"].split("_")[1].split(".")[0])
                by_seq[seq] = _wav_frames(kwargs["audio_bytes"])
            self.assertEqual(sorted(by_seq), list(range(len(by_seq))))
            combined = b"".join(by_seq[i] for i in range(len(by_seq)))
            self.assertEqual(combined, b"".join(chunks))
        finally:
            gate.set()
            client.close()


class TestHttpStreamCircuitBreaker(unittest.TestCase):
    """Circuit breaker: pause dispatch on repeated transient failures, probe
    GET /health to resume, and never let an open breaker stall finalization."""

    def test_breaker_state_transitions_are_deterministic(self):
        clock = _FakeClock()
        breaker = _HealthBreaker(
            failure_threshold=2, cooldown_s=5.0, health=lambda: True, clock=clock.now
        )
        self.assertEqual(breaker.state, "closed")
        self.assertTrue(breaker.allow_dispatch())
        # Below the threshold: still closed.
        breaker.record_failure()
        self.assertTrue(breaker.allow_dispatch())
        # At the threshold: open; dispatch paused.
        breaker.record_failure()
        self.assertEqual(breaker.state, "open")
        self.assertFalse(breaker.allow_dispatch())
        # Before the cooldown elapsed: no probe claim.
        clock.advance(4.9)
        self.assertFalse(breaker.try_begin_probe())
        # After the cooldown: exactly one worker may probe (open -> half_open).
        clock.advance(0.2)
        self.assertTrue(breaker.try_begin_probe())
        self.assertEqual(breaker.state, "half_open")
        self.assertFalse(breaker.allow_dispatch())
        self.assertFalse(breaker.try_begin_probe())  # only one prober at a time
        # A healthy probe closes the breaker.
        breaker.finish_probe(True)
        self.assertEqual(breaker.state, "closed")
        self.assertEqual(breaker.consecutive_failures, 0)
        self.assertTrue(breaker.allow_dispatch())
        # Trip again; a FAILED probe reopens with a FRESH cooldown.
        breaker.record_failure()
        breaker.record_failure()
        self.assertEqual(breaker.state, "open")
        clock.advance(6.0)
        self.assertTrue(breaker.try_begin_probe())
        breaker.finish_probe(False)
        self.assertEqual(breaker.state, "open")
        self.assertFalse(breaker.try_begin_probe())  # cooldown restarted
        clock.advance(6.0)
        self.assertTrue(breaker.try_begin_probe())
        # A failure recorded while half-open reopens immediately.
        breaker.record_failure()
        self.assertEqual(breaker.state, "open")
        # A success always closes.
        breaker.record_success()
        self.assertEqual(breaker.state, "closed")
        # reset() returns to a pristine closed state.
        breaker.record_failure()
        breaker.reset()
        self.assertEqual(breaker.state, "closed")
        self.assertEqual(breaker.consecutive_failures, 0)
        self.assertTrue(breaker.allow_dispatch())

    def test_breaker_pauses_dispatch_and_resumes_after_health_probe(self):
        cfg = AsrServiceConfig(
            stream_transport="http",
            stream_http_max_workers=1,
            stream_chunk_retries=0,
            stream_finalize_timeout_s=5.0,
            stream_breaker_failure_threshold=2,
            stream_breaker_cooldown_s=0.2,
            retry_base_delay_s=0.01,
            retry_max_delay_s=0.02,
        )
        clock = _FakeClock()
        health = {"healthy": False, "probes": 0}

        def fake_health():
            health["probes"] += 1
            return health["healthy"]

        calls = []

        def fake_transcribe(audio_bytes, language, audio_seconds=0.0, filename="x.wav"):
            calls.append(filename)
            if len(calls) <= 2:
                raise AsrUnavailableError("backend down")
            return TranscriptResult("recovered", language, 5, audio_seconds)

        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = fake_transcribe
        client = HttpChunkStreamClient(
            config=cfg, asr_client=mock_asr, health_probe=fake_health, clock=clock.now
        )
        client._wait_or_close = lambda seconds, generation: None
        client.connect("en")
        try:
            # First transient failure: below the threshold, breaker stays closed.
            client.send_chunk(b"\x01\x00" * 1600)
            self.assertTrue(_wait_until(lambda: len(calls) == 1, timeout=2.0))
            self.assertEqual(client._breaker.state, "closed")
            # Second failure trips the breaker open.
            client.send_chunk(b"\x02\x00" * 1600)
            self.assertTrue(_wait_until(lambda: client._breaker.state == "open", timeout=2.0))
            # A third chunk queues but is NOT dispatched while the breaker is open.
            client.send_chunk(b"\x03\x00" * 1600)
            self.assertTrue(_wait_until(lambda: client.queued_chunks == 1, timeout=2.0))
            # Give workers several gated cycles: dispatch stays paused, audio stays queued.
            self.assertFalse(_wait_until(lambda: len(calls) > 2, timeout=0.15))
            self.assertEqual(len(calls), 2)
            # The backend recovers; advance the injected clock past the cooldown.
            health["healthy"] = True
            clock.advance(0.5)
            self.assertTrue(_wait_until(lambda: client._breaker.state == "closed", timeout=2.0))
            self.assertGreaterEqual(health["probes"], 1)
            # The queued chunk is transcribed after resume (never dropped).
            self.assertTrue(_wait_until(lambda: len(calls) == 3, timeout=2.0))
            client.request_stop()
            self.assertTrue(client.wait_for_done(timeout=5.0))
            self.assertEqual(client.finish_status(), "done")
            self.assertEqual(client.segments_received, 1)
            self.assertEqual(client.dropped_chunks, 0)
            self.assertEqual(client.queued_chunks, 0)
        finally:
            client.close()

    def test_open_breaker_does_not_stall_finalization(self):
        cfg = AsrServiceConfig(
            stream_transport="http",
            stream_http_max_workers=1,
            stream_chunk_retries=0,
            stream_finalize_timeout_s=5.0,
            stream_breaker_failure_threshold=1,
            # Long cooldown + a frozen clock: the probe would never fire, so a
            # correct implementation can only drain the queue via the
            # stop-requested bypass.
            stream_breaker_cooldown_s=30.0,
        )
        clock = _FakeClock()
        calls = []

        def fake_transcribe(audio_bytes, language, audio_seconds=0.0, filename="x.wav"):
            calls.append(filename)
            raise AsrUnavailableError("backend down")

        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = fake_transcribe
        client = HttpChunkStreamClient(
            config=cfg, asr_client=mock_asr, health_probe=lambda: False, clock=clock.now
        )
        client._wait_or_close = lambda seconds, generation: None
        client.connect("en")
        try:
            # First chunk fails and trips the breaker open.
            client.send_chunk(b"\x01\x00" * 1600)
            self.assertTrue(_wait_until(lambda: client._breaker.state == "open", timeout=2.0))
            # Queue a second chunk, then end capture: finalization must still
            # attempt the queued chunk instead of hanging on the open breaker.
            client.send_chunk(b"\x02\x00" * 1600)
            client.request_stop()
            self.assertTrue(client.wait_for_done(timeout=3.0))
            self.assertEqual(len(calls), 2)
            self.assertEqual(client.queued_chunks, 0)
            self.assertEqual(client.finish_status(), "error")
            events = client.poll_events(limit=64)
            self.assertEqual([e["type"] for e in events], ["error", "error", "done"])
        finally:
            client.close()


class TestAudioSegmenterAndSignalProcessing(unittest.TestCase):
    """Tests AudioSegmenter voice gate, normalizer, and resampler."""

    def test_pcm16_to_wav_produces_valid_16khz_mono_header(self):
        wav_bytes = pcm16_to_wav(b"\x00\x00" * 320, sample_rate_hz=16000)
        self.assertTrue(wav_bytes.startswith(b"RIFF"))
        self.assertIn(b"WAVE", wav_bytes[:16])
        with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
            self.assertEqual(wf.getframerate(), 16000)
            self.assertEqual(wf.getnchannels(), 1)
            self.assertEqual(wf.getsampwidth(), 2)

    def test_segmenter_auto_emits_on_pause_without_flush_and_respeaks(self):
        emitted = []
        seg = AudioSegmenter(
            capture_rate=16000,
            chunk_interval_s=10.0,
            silence_ms=300.0,
            min_chunk_seconds=0.1,
            on_chunk=emitted.append,
        )
        # Pure low-level room tone (< abs floor) -> no chunk.
        _feed_blocks(seg, np.zeros(3200, dtype=np.float32))
        self.assertEqual(len(emitted), 0)

        # Speech followed by a pause automatically emits WITHOUT flush()/stop.
        speech = _modulated_tone(0.8, amp=0.05)
        _feed_blocks(seg, speech)
        self.assertEqual(len(emitted), 0)
        _feed_blocks(seg, np.zeros(9600, dtype=np.float32))  # 0.6 s pause
        self.assertEqual(len(emitted), 1)
        self.assertEqual(seg.chunks_emitted, 1)
        self.assertEqual(seg.chunks_discarded, 0)
        self.assertGreater(len(emitted[0]), 2 * 16000 * 0.1)
        pcm = np.frombuffer(emitted[0], dtype=np.int16).astype(np.float64) / 32767.0
        self.assertGreater(float(np.sqrt(np.mean(pcm * pcm))), 0.05)

        # Re-speaking after the auto-emitted pause emits another chunk live.
        _feed_blocks(seg, speech)
        _feed_blocks(seg, np.zeros(9600, dtype=np.float32))
        self.assertEqual(len(emitted), 2)
        seg.flush()
        self.assertEqual(len(emitted), 2)

    def test_segmenter_emits_heartbeats_during_continuous_speech(self):
        emitted = []
        seg = AudioSegmenter(
            capture_rate=16000,
            chunk_interval_s=1.0,
            silence_ms=10000.0,
            min_chunk_seconds=0.1,
            on_chunk=emitted.append,
        )
        _feed_blocks(seg, np.zeros(3200, dtype=np.float32))
        _feed_blocks(seg, _modulated_tone(3.2, amp=0.05))
        self.assertEqual(len(emitted), 3)
        durations = [len(c) / 2.0 / 16000.0 for c in emitted]
        # Word-gap-aware heartbeats may cut slightly BEFORE the interval
        # deadline, but never stretch a chunk past it.
        for duration in durations:
            self.assertGreaterEqual(duration, 0.70)
            self.assertLessEqual(duration, 1.05)
        self.assertGreater(sum(durations), 2.6)
        seg.flush()
        self.assertGreaterEqual(len(emitted), 3)
        total = sum(len(c) / 2.0 / 16000.0 for c in emitted)
        self.assertAlmostEqual(total, 3.2, delta=0.35)

    def test_segmenter_trims_edge_silence_and_rejects_transient_clicks(self):
        # Speech with long silent head/tail is trimmed before upload, so
        # Whisper is not fed mostly-silence chunks.
        emitted = []
        seg = AudioSegmenter(
            capture_rate=16000,
            chunk_interval_s=10.0,
            silence_ms=300.0,
            min_chunk_seconds=0.1,
            on_chunk=emitted.append,
        )
        speech = _modulated_tone(0.7, amp=0.05)
        signal = np.concatenate(
            [
                np.zeros(16000, dtype=np.float32),
                speech,
                np.zeros(24000, dtype=np.float32),
            ]
        )
        _feed_blocks(seg, signal)
        self.assertEqual(len(emitted), 1)
        pcm_dur = len(emitted[0]) / 2.0 / 16000.0
        self.assertLess(pcm_dur, 1.05)
        self.assertGreater(pcm_dur, 0.65)

        # Two brief clicks separated by a long silence must not count as
        # sustained speech (which used to trigger Whisper hallucinations).
        clicks_emitted = []
        seg2 = AudioSegmenter(
            capture_rate=16000,
            chunk_interval_s=10.0,
            silence_ms=10000.0,
            min_chunk_seconds=0.05,
            on_chunk=clicks_emitted.append,
        )
        clicks = np.zeros(16000, dtype=np.float32)
        clicks[4000:4080] = 0.2
        clicks[12000:12080] = 0.2
        _feed_blocks(seg2, clicks)
        _feed_blocks(seg2, np.zeros(1600, dtype=np.float32))
        seg2.flush()
        self.assertEqual(clicks_emitted, [])
        self.assertGreaterEqual(seg2.chunks_discarded, 1)

    def test_segmenter_heartbeat_cuts_at_quiet_word_gap_without_losing_audio(self):
        emitted = []
        seg = AudioSegmenter(
            capture_rate=16000,
            chunk_interval_s=2.0,
            silence_ms=10000.0,
            min_chunk_seconds=0.1,
            on_chunk=emitted.append,
        )
        # Continuous voice-level blocks through the lookahead window, with a
        # quiet dip around 1.9 s: the cut should happen at that dip (before
        # the 2.0 s deadline) and carry the dip contiguously into the next
        # chunk, keeping every sample exactly once.
        rng = np.random.default_rng(5)
        speech = _modulated_tone(1.88, amp=0.05)
        gap = np.zeros(1600, dtype=np.float32)  # 100 ms word gap
        after = _modulated_tone(1.2, amp=0.05)
        signal = np.concatenate([speech, gap, after])
        signal = signal + rng.normal(0, 1e-5, signal.size).astype(np.float32)
        _feed_blocks(seg, signal)
        self.assertGreaterEqual(len(emitted), 1)
        # First chunk contains the first phrase (not the later speech) and
        # ends before the 2.0 s heartbeat deadline (word gap cut).
        first_sec = len(emitted[0]) / 2.0 / 16000.0
        self.assertLess(first_sec, 1.99)
        # Flushing delivers all remaining speech; total output spans both
        # phrases and does not loop/repeat them.
        seg.flush()
        total_sec = sum(len(c) / 2.0 / 16000.0 for c in emitted)
        self.assertGreater(total_sec, 2.6)
        self.assertLess(total_sec, 3.6)

    def test_segmenter_rejects_silence_steady_noise_and_constant_tone(self):
        for name, signal in [
            ("zeros", np.zeros(32000, dtype=np.float32)),
            (
                "white-noise",
                np.random.default_rng(3)
                .normal(0.0, 0.005, 32000)
                .astype(np.float32),
            ),
            (
                "constant-sine",
                (
                    0.05
                    * np.sin(2.0 * np.pi * 440.0 * np.arange(32000) / 16000.0)
                ).astype(np.float32),
            ),
        ]:
            with self.subTest(signal=name):
                emitted = []
                seg = AudioSegmenter(
                    capture_rate=16000,
                    chunk_interval_s=2.0,
                    silence_ms=1000.0,
                    on_chunk=emitted.append,
                )
                _feed_blocks(seg, signal[: 3 * 16000])
                seg.flush()
                self.assertEqual(len(emitted), 0)

    def test_segmenter_handles_extreme_quiet_and_loud_levels_without_clipping(self):
        for name, amp, ambient in [("quiet", 2e-4, 5e-5), ("loud", 0.8, 0.001)]:
            with self.subTest(level=name):
                rng = np.random.default_rng(7)
                signal = np.concatenate(
                    [
                        np.zeros(3200, dtype=np.float32),
                        _modulated_tone(0.8, amp=amp),
                        np.zeros(9600, dtype=np.float32),
                    ]
                )
                signal = signal + rng.normal(0, ambient, signal.size).astype(np.float32)
                emitted = []
                seg = AudioSegmenter(
                    capture_rate=16000,
                    chunk_interval_s=10.0,
                    silence_ms=300.0,
                    min_chunk_seconds=0.1,
                    on_chunk=emitted.append,
                )
                _feed_blocks(seg, signal.astype(np.float32))
                seg.flush()
                self.assertEqual(len(emitted), 1)
                pcm = np.frombuffer(emitted[0], dtype=np.int16)
                self.assertLessEqual(int(np.max(np.abs(pcm.astype(np.int32)))), 32767)
                float_pcm = pcm.astype(np.float64) / 32767.0
                rms = float(np.sqrt(np.mean(float_pcm * float_pcm)))
                if name == "quiet":
                    self.assertAlmostEqual(rms, 0.1, delta=0.02)
                else:
                    # Loud speech stays loud (never limited/attenuated).
                    self.assertGreater(rms, 0.15)

    def test_segmenter_immediate_speech_and_initial_noise_floor(self):
        emitted = []
        seg = AudioSegmenter(
            capture_rate=16000,
            chunk_interval_s=10.0,
            silence_ms=300.0,
            on_chunk=emitted.append,
        )
        # Speech starting at sample 0 (no lead-in silence).
        _feed_blocks(seg, _modulated_tone(0.8, amp=0.05))
        self.assertEqual(len(emitted), 0)
        _feed_blocks(seg, np.zeros(9600, dtype=np.float32))
        self.assertEqual(len(emitted), 1)

        # Warm-idle seeded ambient floor suppresses steady ambient noise from
        # the very first block instead of mistaking it for speech.
        emitted2 = []
        seg2 = AudioSegmenter(
            capture_rate=16000,
            chunk_interval_s=10.0,
            silence_ms=500.0,
            initial_noise_floor=0.0005,
            on_chunk=emitted2.append,
        )
        rng = np.random.default_rng(11)
        ambient = rng.normal(0, 0.0005, 32000).astype(np.float32)
        _feed_blocks(seg2, ambient)
        self.assertEqual(len(emitted2), 0)
        # A clearly louder modulated speech over the same ambient still emits.
        speech = _modulated_tone(0.8, amp=0.02)
        _feed_blocks(seg2, speech)
        _feed_blocks(seg2, np.zeros(9600, dtype=np.float32))
        self.assertEqual(len(emitted2), 1)

    def test_segmenter_callback_rejection_and_exception_do_not_break_stream(self):
        results = [False]

        def callback(_pcm):
            if results[0] is False:
                return False
            raise RuntimeError("callback exploded")

        seg = AudioSegmenter(
            capture_rate=16000,
            chunk_interval_s=10.0,
            silence_ms=300.0,
            on_chunk=callback,
        )
        _feed_blocks(seg, _modulated_tone(0.8, amp=0.05))
        _feed_blocks(seg, np.zeros(9600, dtype=np.float32))
        self.assertEqual(seg.chunks_discarded, 1)
        self.assertEqual(seg.chunks_emitted, 0)
        # The callback raising must also be contained, not abort feed().
        results[0] = True
        _feed_blocks(seg, _modulated_tone(0.8, amp=0.05))
        _feed_blocks(seg, np.zeros(9600, dtype=np.float32))
        self.assertEqual(seg.chunks_discarded, 2)
        self.assertEqual(seg.chunks_emitted, 0)

    def test_normalize_audio_boosts_quiet_and_never_limits_loud(self):
        t = np.arange(16000, dtype=np.float64) / 16000.0
        quiet = (0.001 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
        boosted = normalize_audio(quiet)
        rms = float(np.sqrt(np.mean(boosted.astype(np.float64) ** 2)))
        self.assertAlmostEqual(rms, 0.1, delta=0.01)
        self.assertLessEqual(float(np.max(np.abs(boosted))), 0.98 + 1e-6)

        loud = (0.8 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
        self.assertTrue(np.allclose(normalize_audio(loud), loud))

        over = (1.2 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
        scaled = normalize_audio(over)
        self.assertAlmostEqual(float(np.max(np.abs(scaled))), 0.999, places=4)
        # Pure linear scaling preserves waveform shape (no clipping/limiting).
        self.assertTrue(np.allclose(scaled, over * (0.999 / 1.2), atol=1e-5))

    def test_resample_audio_preserves_duration_and_antialiases_downsampling(self):
        t48 = np.arange(48000, dtype=np.float64) / 48000.0
        tone48 = (0.5 * np.sin(2 * np.pi * 440 * t48)).astype(np.float32)
        out = resample_audio(tone48, 48000, 16000)
        self.assertEqual(out.size, 16000)
        self.assertAlmostEqual(
            float(np.sqrt(np.mean(out.astype(np.float64) ** 2))), 0.35355, delta=0.01
        )

        # 10 kHz cannot be represented at 16 kHz; the low-pass must reject it
        # instead of folding it back as an alias.
        high48 = (0.5 * np.sin(2 * np.pi * 10000 * t48)).astype(np.float32)
        high_out = resample_audio(high48, 48000, 16000)
        self.assertEqual(high_out.size, 16000)
        self.assertLess(float(np.sqrt(np.mean(high_out.astype(np.float64) ** 2))), 0.02)

        # Upsampling triples the sample count and preserves constant level.
        up = resample_audio(np.full(16000, 0.25, dtype=np.float32), 16000, 48000)
        self.assertEqual(up.size, 48000)
        self.assertTrue(np.allclose(up, 0.25, atol=1e-6))

        # Resampling short 20 ms mixer ticks independently must not create a
        # periodic boundary artifact (edge padding instead of zero padding).
        t48_2s = np.arange(48000 * 2, dtype=np.float64) / 48000.0
        sine48 = (0.25 * np.sin(2 * np.pi * 440.0 * t48_2s)).astype(np.float32)
        tick = 960  # 20 ms at 48 kHz
        pieces = [
            resample_audio(sine48[i:i + tick], 48000, 16000)
            for i in range(0, sine48.size, tick)
        ]
        joined = np.concatenate(pieces)
        t16_2s = np.arange(joined.size, dtype=np.float64) / 16000.0
        ideal = 0.25 * np.sin(2 * np.pi * 440.0 * t16_2s)
        err_rms = float(np.sqrt(np.mean((joined - ideal) ** 2)))
        self.assertLess(err_rms, 0.001)

    def test_streaming_resampler_joins_ticks_seamlessly_and_aligns_time(self):
        tick_src = 960  # 20 ms at 48 kHz
        for src_rate in (48000, 44100):
            tick_src = int(round(src_rate * 0.02))
            total_ticks = 100
            source = np.zeros(tick_src * total_ticks, dtype=np.float32)
            t = np.arange(source.size, dtype=np.float64) / float(src_rate)
            source[:] = (0.25 * np.sin(2 * np.pi * 440.0 * t)).astype(np.float32)
            rs = StreamingResampler(src_rate, 16000)
            for i in range(3):
                rs.push(source[i * tick_src:(i + 1) * tick_src])
            out = []
            for i in range(3, total_ticks):
                rs.push(source[i * tick_src:(i + 1) * tick_src])
                self.assertGreaterEqual(rs.available_outputs(), 320)
                out.append(rs.pull(320))
            joined = np.concatenate(out)
            self.assertEqual(joined.size, (total_ticks - 3) * 320)
            t_out = np.arange(joined.size, dtype=np.float64) / 16000.0
            ideal = 0.25 * np.sin(2 * np.pi * 440.0 * t_out)
            err = joined.astype(np.float64) - ideal
            err_rms = float(np.sqrt(np.mean(err ** 2)))
            self.assertLess(err_rms, 2e-3)
            self.assertLess(float(np.max(np.abs(err))), 7e-3)

    def test_downmix_to_mono_keeps_active_channels_and_fixes_polarity(self):
        t = np.arange(1000, dtype=np.float64) / 48000.0
        tone = (0.4 * np.sin(2 * np.pi * 500.0 * t)).astype(np.float32)
        dead = np.zeros_like(tone)
        self.assertTrue(np.allclose(downmix_to_mono(np.stack([tone, dead], axis=1)), tone))
        self.assertTrue(np.allclose(downmix_to_mono(np.stack([tone, tone], axis=1)), tone))
        self.assertTrue(
            np.allclose(downmix_to_mono(np.stack([tone, -tone], axis=1)), tone, atol=1e-6)
        )


class _FakeCapture:
    """Scriptable capture double implementing MicrophoneCapture's surface."""

    def __init__(self):
        self.sample_rate_hz = 16000
        self.capture_rate = 16000
        self.ambient_rms = 0.0
        self.armed = False
        self.recording = False
        self.streaming = False
        self.segmenter = None
        self.segmenters = []
        self.arm_calls = 0
        self.disarm_calls = 0
        self.check_calls = 0
        self.start_calls = 0
        self.start_streaming_calls = 0
        self.stop_calls = 0
        self.stop_streaming_calls = 0
        self.cancel_calls = 0
        self.arm_error = None
        self.check_error = None
        self.start_error = None
        self.start_streaming_error = None
        self.stop_error = None
        self.stop_streaming_error = None
        self.last_chunk = RecordingChunk(
            data=b"RIFFfake", sample_rate_hz=16000, duration_seconds=1.0
        )

    @property
    def is_armed(self):
        return self.armed

    @property
    def is_streaming(self):
        return self.streaming

    def arm(self):
        self.arm_calls += 1
        if self.arm_error is not None:
            raise self.arm_error
        self.armed = True

    def disarm(self):
        self.disarm_calls += 1
        self.armed = False
        self.recording = False
        self.streaming = False
        self.segmenter = None

    def check_access(self):
        self.check_calls += 1
        if self.check_error is not None:
            raise self.check_error

    def start(self):
        self.start_calls += 1
        if self.start_error is not None:
            raise self.start_error
        self.recording = True
        self.streaming = False
        self.segmenter = None

    def start_streaming(self, segmenter):
        self.start_streaming_calls += 1
        if self.start_streaming_error is not None:
            raise self.start_streaming_error
        self.recording = True
        self.streaming = True
        self.segmenter = segmenter
        self.segmenters.append(segmenter)

    def stop(self):
        if not self.recording:
            raise CaptureError("not recording")
        self.recording = False
        self.stop_calls += 1
        if self.stop_error is not None:
            raise self.stop_error
        return self.last_chunk

    def stop_streaming(self):
        if not self.recording:
            raise CaptureError("not recording")
        if self.stop_streaming_error is not None:
            raise self.stop_streaming_error
        self.recording = False
        self.streaming = False
        self.stop_streaming_calls += 1
        seg = self.segmenter
        self.segmenter = None
        if seg is not None:
            seg.flush()
            return int(getattr(seg, "chunks_emitted", 0) or 0)
        return 0

    def cancel(self):
        self.cancel_calls += 1
        self.armed = False
        self.recording = False
        self.streaming = False
        self.segmenter = None


class _FakeStream:
    """Minimal stream client used to exercise service session lifecycle."""

    def __init__(
        self,
        status="done",
        segments=0,
        finished=False,
        finished_on_stop=True,
        error_message=None,
    ):
        self._status = status
        self.segments_received = segments
        self._finished = finished
        self.finished_on_stop = finished_on_stop
        self.error_message = error_message
        self.connected = True
        self.stop_requested = False
        self.closed = False
        self.sent = []
        self.events = []
        self.dropped_chunks = 0
        self.queued_chunks = 0
        self.last_error_message = error_message
        self.last_error_code = None
        self.language = None

    def connect(self, language):
        self.language = language

    @property
    def is_connected(self):
        return self.connected

    @property
    def finished(self):
        return self._finished

    def send_chunk(self, pcm):
        if self.stop_requested:
            return False
        self.sent.append(pcm)
        return True

    def request_stop(self):
        if self.stop_requested:
            return
        self.stop_requested = True
        if self.finished_on_stop:
            self._finished = True

    def wait_for_done(self, timeout=None):
        return self._finished

    def finish_status(self):
        return self._status

    def poll_events(self, limit=32):
        out = self.events[:limit]
        del self.events[:limit]
        return out

    def close(self):
        self.closed = True
        self.connected = False


class _FakeWebSocket:
    """In-memory websocket-client double for the WS stream transport tests."""

    def __init__(self):
        self.sent = []
        self.incoming = []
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
        with self._lock:
            if self.incoming:
                item = self.incoming.pop(0)
                if isinstance(item, Exception):
                    raise item
                return item
        time.sleep(0.01)
        import websocket as _websocket

        raise _websocket.WebSocketTimeoutException()

    def close(self):
        self.connected = False
        self.closed = True


class TestTranscriptionService(unittest.TestCase):
    """Tests streaming/batch orchestration, races, and error ordering."""

    def _make_service(self, config=None):
        if config is None:
            # The production default transport is "ws"; service tests stay
            # offline/deterministic by pinning the HTTP transport unless a
            # test explicitly asks for something else.
            config = AsrServiceConfig(stream_transport="http")
        service = TranscriptionService(config=config)
        capture = _FakeCapture()
        service._capture = capture
        service.set_language("en")
        return service, capture

    def test_streaming_service_live_transcript_auto_pause_and_respeak(self):
        cfg = AsrServiceConfig(
            stream_enabled=True,
            stream_transport="http",
            stream_http_max_workers=1,
            stream_finalize_timeout_s=2.0,
            stream_chunk_interval_s=10.0,
            stream_silence_ms=200.0,
            stream_chunk_min_seconds=0.1,
        )
        counter = itertools.count(1)

        def fake_transcribe(audio_bytes, language, audio_seconds=0.0, filename="x.wav"):
            n = next(counter)
            time.sleep(0.005)
            return TranscriptResult(f"hola-{n}", language, 12, audio_seconds)

        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = fake_transcribe
        service = TranscriptionService(asr_client=mock_asr, config=cfg)
        capture = _FakeCapture()
        service._capture = capture
        service.set_language("en")
        try:
            service.set_mic_enabled(True)
            self.assertTrue(service.mic_enabled)
            self.assertEqual(capture.arm_calls, 1)
            service.drain_events()

            service.start_recording()
            self.assertEqual(service.state, RecordingState.RECORDING)
            self.assertEqual(len(capture.segmenters), 1)
            seg = capture.segmenters[0]

            # Speaks, then pauses ~0.6 s: chunk auto-sends WITHOUT stop/flush.
            _feed_blocks(seg, _modulated_tone(0.8, amp=0.05))
            _feed_blocks(seg, np.zeros(9600, dtype=np.float32))
            events = _drain_until(service, lambda evs: _has_transcript(evs, "hola-1"))
            self.assertTrue(_has_transcript(events, "hola-1"))
            self.assertEqual(service.state, RecordingState.RECORDING)
            self.assertTrue(capture.streaming)
            payload = next(
                p
                for k, p in events
                if k == EVENT_STREAM_TRANSCRIPT and str(p) == "hola-1"
            )
            self.assertIsInstance(payload, StreamTranscriptText)
            self.assertIsInstance(payload, str)
            self.assertEqual(payload.elapsed_ms, 12)
            self.assertEqual(payload.language, "en")

            # Re-speaks: another live transcript arrives while still recording.
            _feed_blocks(seg, _modulated_tone(0.8, amp=0.05))
            _feed_blocks(seg, np.zeros(9600, dtype=np.float32))
            events2 = _drain_until(service, lambda evs: _has_transcript(evs, "hola-2"))
            self.assertTrue(_has_transcript(events2, "hola-2"))
            self.assertEqual(service.state, RecordingState.RECORDING)

            service.stop_recording()
            final_events = _drain_until(
                service,
                lambda evs: any(
                    k == EVENT_STATE and p == RecordingState.IDLE for k, p in evs
                ),
            )
            self.assertTrue(
                any(
                    k == EVENT_STATE and p == RecordingState.IDLE
                    for k, p in final_events
                )
            )
            self.assertTrue(
                _wait_until(lambda: service.pending_sessions == 0, timeout=2.0)
            )
            self.assertEqual(service.state, RecordingState.IDLE)
            self.assertEqual(
                [r.text for r in service.history], ["hola-1", "hola-2"]
            )
            all_events = events + events2 + final_events
            self.assertFalse(any(k == EVENT_ERROR for k, _ in all_events))
        finally:
            service.shutdown()

    def test_stopping_session_drains_in_background_while_new_recording_starts(self):
        cfg = AsrServiceConfig(
            stream_enabled=True,
            stream_transport="http",
            stream_http_max_workers=2,
            stream_finalize_timeout_s=3.0,
            stream_chunk_interval_s=10.0,
            stream_silence_ms=200.0,
            stream_chunk_min_seconds=0.1,
        )
        first_started = threading.Event()
        release_first = threading.Event()
        calls = []
        lock = threading.Lock()

        def fake_transcribe(audio_bytes, language, audio_seconds=0.0, filename="x.wav"):
            with lock:
                calls.append(filename)
                idx = len(calls)
            if idx == 1:
                first_started.set()
                release_first.wait(3.0)
            return TranscriptResult(f"text-{idx}", language, 10, audio_seconds)

        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = fake_transcribe
        service = TranscriptionService(asr_client=mock_asr, config=cfg)
        capture = _FakeCapture()
        service._capture = capture
        service.set_language("en")
        try:
            service.set_mic_enabled(True)
            service.drain_events()
            service.start_recording()
            seg1 = capture.segmenters[0]
            _feed_blocks(seg1, _modulated_tone(0.8, amp=0.05))
            _feed_blocks(seg1, np.zeros(9600, dtype=np.float32))
            self.assertTrue(first_started.wait(1.5))

            started_stop = time.monotonic()
            service.stop_recording()
            self.assertLess(time.monotonic() - started_stop, 0.5)
            self.assertEqual(service.state, RecordingState.TRANSCRIBING)

            # Start a fresh recording immediately; it must not wait for the old
            # in-flight chunk to finish.
            service.start_recording()
            self.assertEqual(service.state, RecordingState.RECORDING)
            self.assertEqual(len(capture.segmenters), 2)
            seg2 = capture.segmenters[1]

            release_first.set()
            events = _drain_until(service, lambda evs: _has_transcript(evs, "text-1"))
            self.assertTrue(_has_transcript(events, "text-1"))
            # Old transcript arrived while the new recording is still live.
            self.assertEqual(service.state, RecordingState.RECORDING)

            _feed_blocks(seg2, _modulated_tone(0.8, amp=0.05))
            _feed_blocks(seg2, np.zeros(9600, dtype=np.float32))
            events2 = _drain_until(service, lambda evs: _has_transcript(evs, "text-2"))
            self.assertTrue(_has_transcript(events2, "text-2"))
            self.assertEqual(service.state, RecordingState.RECORDING)

            service.stop_recording()
            final_events = _drain_until(
                service,
                lambda evs: any(
                    k == EVENT_STATE and p == RecordingState.IDLE for k, p in evs
                ),
            )
            self.assertTrue(
                any(
                    k == EVENT_STATE and p == RecordingState.IDLE
                    for k, p in final_events
                )
            )
            self.assertTrue(
                _wait_until(lambda: service.pending_sessions == 0, timeout=2.0)
            )
            self.assertEqual(capture.start_streaming_calls, 2)
            self.assertEqual(capture.stop_streaming_calls, 2)
            self.assertEqual(service.state, RecordingState.IDLE)
            self.assertEqual(
                [r.text for r in service.history], ["text-1", "text-2"]
            )
        finally:
            release_first.set()
            service.shutdown()

    def test_stream_fatal_end_stops_capture_preserves_warm_mic_and_reports_error(self):
        cfg = AsrServiceConfig(stream_enabled=True, stream_finalize_timeout_s=1.0)
        service, capture = self._make_service(cfg)
        stream = _FakeStream(
            status="disconnected", finished=True, finished_on_stop=False,
            error_message="link lost",
        )
        try:
            service.set_mic_enabled(True)
            service.drain_events()
            with patch.object(service, "_try_open_stream", return_value=stream):
                service.start_recording()
            events = _drain_until(
                service,
                lambda evs: any(k == EVENT_ERROR for k, _ in evs)
                and service.pending_sessions == 0,
            )
            kinds = [k for k, _ in events]
            self.assertIn(EVENT_ERROR, kinds)
            state_payloads = [p for k, p in events if k == EVENT_STATE]
            self.assertEqual(
                state_payloads,
                [
                    RecordingState.RECORDING,
                    RecordingState.TRANSCRIBING,
                    RecordingState.IDLE,
                ],
            )
            error_index = next(
                i for i, (k, _) in enumerate(events) if k == EVENT_ERROR
            )
            idle_index = next(
                i
                for i, (k, p) in enumerate(events)
                if k == EVENT_STATE and p == RecordingState.IDLE
            )
            self.assertLess(idle_index, error_index)
            error_messages = [str(p) for k, p in events if k == EVENT_ERROR]
            self.assertIn("link lost", error_messages)
            self.assertEqual(capture.stop_streaming_calls, 1)
            self.assertFalse(capture.streaming)
            # Never disarm the warm microphone on a transport failure.
            self.assertEqual(capture.disarm_calls, 0)
            self.assertTrue(capture.armed)
            self.assertTrue(stream.closed)
            self.assertEqual(service.state, RecordingState.IDLE)
        finally:
            service.shutdown()

    def test_batch_recording_emits_transcript_and_idle(self):
        cfg = AsrServiceConfig(stream_enabled=False)
        mock_asr = MagicMock()
        mock_asr.transcribe.return_value = TranscriptResult(
            "batch hi", "en", 55, 0.5
        )
        service = TranscriptionService(asr_client=mock_asr, config=cfg)
        capture = _FakeCapture()
        capture.last_chunk = RecordingChunk(
            data=b"RIFF-batch", sample_rate_hz=16000, duration_seconds=0.5
        )
        service._capture = capture
        service.set_language("en")
        try:
            service.set_mic_enabled(True)
            service.drain_events()
            service.start_recording()
            self.assertEqual(service.state, RecordingState.RECORDING)
            self.assertEqual(capture.start_calls, 1)
            service.stop_recording()
            events = _drain_until(
                service,
                lambda evs: any(k == EVENT_TRANSCRIPT for k, _ in evs)
                and service.pending_sessions == 0,
            )
            transcripts = [p for k, p in events if k == EVENT_TRANSCRIPT]
            self.assertEqual(len(transcripts), 1)
            self.assertEqual(transcripts[0].text, "batch hi")
            self.assertEqual(service.history[-1].text, "batch hi")
            self.assertTrue(
                _wait_until(
                    lambda: any(
                        k == EVENT_STATE and p == RecordingState.IDLE
                        for k, p in service.drain_events()
                    ),
                    timeout=1.0,
                )
                or service.state == RecordingState.IDLE
            )
            mock_asr.transcribe.assert_called_once()
            kwargs = mock_asr.transcribe.call_args.kwargs
            self.assertEqual(kwargs["audio_bytes"], b"RIFF-batch")
            self.assertEqual(kwargs["language"], "en")
            self.assertEqual(kwargs["audio_seconds"], 0.5)
        finally:
            service.shutdown()

    def _batch_service(self, cfg, mock_asr):
        service = TranscriptionService(asr_client=mock_asr, config=cfg)
        capture = _FakeCapture()
        capture.last_chunk = RecordingChunk(
            data=b"RIFF-batch", sample_rate_hz=16000, duration_seconds=0.5
        )
        service._capture = capture
        return service

    def test_batch_transient_failure_is_retried_then_succeeds(self):
        cfg = AsrServiceConfig(
            stream_enabled=False,
            retry_base_delay_s=0.01,
            retry_max_delay_s=0.02,
            batch_chunk_retries=2,
        )
        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = [
            AsrUnavailableError("blip"),
            TranscriptResult("recovered batch", "en", 12, 0.5),
        ]
        service = self._batch_service(cfg, mock_asr)
        try:
            service.set_mic_enabled(True)
            service.drain_events()
            service.start_recording()
            service.stop_recording()
            events = _drain_until(
                service,
                lambda evs: any(k == EVENT_TRANSCRIPT for k, _ in evs)
                and service.pending_sessions == 0,
                timeout=3.0,
            )
            transcripts = [p for k, p in events if k == EVENT_TRANSCRIPT]
            self.assertEqual(len(transcripts), 1)
            self.assertEqual(transcripts[0].text, "recovered batch")
            self.assertEqual(mock_asr.transcribe.call_count, 2)
        finally:
            service.shutdown()

    def test_batch_transient_failures_exhausted_reports_error(self):
        cfg = AsrServiceConfig(
            stream_enabled=False,
            retry_base_delay_s=0.01,
            retry_max_delay_s=0.02,
            batch_chunk_retries=1,
        )
        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = AsrUnavailableError("backend down")
        service = self._batch_service(cfg, mock_asr)
        try:
            service.set_mic_enabled(True)
            service.drain_events()
            service.start_recording()
            service.stop_recording()
            events = _drain_until(
                service,
                lambda evs: any(k == EVENT_ERROR for k, _ in evs)
                and service.pending_sessions == 0,
                timeout=3.0,
            )
            # Initial attempt + 1 retry.
            self.assertEqual(mock_asr.transcribe.call_count, 2)
            errors = [p for k, p in events if k == EVENT_ERROR]
            self.assertTrue(errors)
            self.assertIn("backend down", errors[0])
        finally:
            service.shutdown()

    def test_batch_non_retryable_error_is_not_retried(self):
        cfg = AsrServiceConfig(
            stream_enabled=False,
            retry_base_delay_s=0.01,
            batch_chunk_retries=3,
        )
        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = AsrError("rejected by service")
        service = self._batch_service(cfg, mock_asr)
        try:
            service.set_mic_enabled(True)
            service.drain_events()
            service.start_recording()
            service.stop_recording()
            _drain_until(
                service,
                lambda evs: any(k == EVENT_ERROR for k, _ in evs)
                and service.pending_sessions == 0,
                timeout=3.0,
            )
            self.assertEqual(mock_asr.transcribe.call_count, 1)
        finally:
            service.shutdown()

    def test_shutdown_cancels_capture_and_suppresses_further_events(self):
        cfg = AsrServiceConfig(stream_enabled=True, stream_finalize_timeout_s=1.0)
        service, capture = self._make_service(cfg)
        stream = _FakeStream(
            status="disconnected", finished=False, finished_on_stop=False
        )
        try:
            service.set_mic_enabled(True)
            service.drain_events()
            with patch.object(service, "_try_open_stream", return_value=stream):
                service.start_recording()
            self.assertEqual(service.state, RecordingState.RECORDING)
            service.drain_events()
            service.shutdown()
            self.assertEqual(service.state, RecordingState.IDLE)
            self.assertEqual(capture.cancel_calls, 1)
            self.assertTrue(stream.closed)
            self.assertTrue(
                _wait_until(lambda: service.pending_sessions == 0, timeout=2.0)
            )
            time.sleep(0.05)
            self.assertEqual(service.drain_events(), [])
            # Idempotent / safe to call again.
            service.shutdown()
        finally:
            service.shutdown()

    def test_mic_toggle_failure_and_recovery(self):
        service, capture = self._make_service(
            AsrServiceConfig(stream_enabled=False)
        )
        try:
            capture.arm_error = CaptureError("No microphone found")
            service.set_mic_enabled(True)
            self.assertFalse(service.mic_enabled)
            events = service.drain_events()
            self.assertEqual(
                events,
                [
                    (EVENT_MIC_ENABLED, False),
                    (EVENT_ERROR, "No microphone found"),
                ],
            )
            self.assertFalse(service.toggle_mic_enabled())
            self.assertFalse(service.mic_enabled)
            self.assertEqual(
                service.drain_events(),
                [
                    (EVENT_MIC_ENABLED, False),
                    (EVENT_ERROR, "No microphone found"),
                ],
            )

            capture.arm_error = None
            self.assertTrue(service.toggle_mic_enabled())
            self.assertTrue(service.mic_enabled)
            self.assertEqual(service.drain_events(), [(EVENT_MIC_ENABLED, True)])

            service.set_mic_enabled(False)
            self.assertFalse(service.mic_enabled)
            self.assertEqual(capture.disarm_calls, 1)
            self.assertEqual(service.drain_events(), [(EVENT_MIC_ENABLED, False)])
        finally:
            service.shutdown()

    def test_start_failure_restores_state_and_closes_stream(self):
        cfg = AsrServiceConfig(stream_enabled=True, stream_finalize_timeout_s=1.0)
        service, capture = self._make_service(cfg)
        try:
            capture.check_error = CaptureError("access blocked")
            service.start_recording()
            events = service.drain_events()
            self.assertEqual(
                [p for k, p in events if k == EVENT_STATE],
                [RecordingState.RECORDING, RecordingState.IDLE],
            )
            self.assertIn(
                (EVENT_ERROR, "access blocked"), events
            )
            self.assertEqual(service.state, RecordingState.IDLE)
            self.assertEqual(service.pending_sessions, 0)

            capture.check_error = None
            capture.start_streaming_error = CaptureError("stream busy")
            stream = _FakeStream()
            with patch.object(service, "_try_open_stream", return_value=stream):
                service.start_recording()
            events2 = service.drain_events()
            self.assertEqual(
                [p for k, p in events2 if k == EVENT_STATE],
                [RecordingState.RECORDING, RecordingState.IDLE],
            )
            self.assertIn((EVENT_ERROR, "stream busy"), events2)
            self.assertTrue(stream.closed)
            self.assertEqual(service.state, RecordingState.IDLE)
            self.assertEqual(service.pending_sessions, 0)
        finally:
            service.shutdown()

    def test_max_duration_timer_auto_stops_recording(self):
        cfg = AsrServiceConfig(
            stream_enabled=True,
            stream_finalize_timeout_s=1.0,
            max_recording_seconds=0.15,
        )
        service, capture = self._make_service(cfg)
        stream = _FakeStream(status="done", segments=1, finished_on_stop=True)
        try:
            with patch.object(service, "_try_open_stream", return_value=stream):
                service.start_recording()
            self.assertEqual(service.state, RecordingState.RECORDING)
            self.assertTrue(
                _wait_until(lambda: stream.stop_requested, timeout=2.0)
            )
            self.assertEqual(capture.stop_streaming_calls, 1)
            self.assertTrue(
                _wait_until(lambda: service.state == RecordingState.IDLE, timeout=2.0)
            )
            self.assertTrue(
                _wait_until(lambda: service.pending_sessions == 0, timeout=2.0)
            )
            self.assertEqual(service.state, RecordingState.IDLE)
        finally:
            service.shutdown()

    def test_silent_background_session_suppresses_error_while_new_recording_active(self):
        cfg = AsrServiceConfig(stream_enabled=True, stream_finalize_timeout_s=5.0)
        service, capture = self._make_service(cfg)
        stream1 = _FakeStream(
            status="done", segments=0, finished=False, finished_on_stop=False
        )
        stream2 = _FakeStream(
            status="done", segments=1, finished=False, finished_on_stop=False
        )
        try:
            service.set_mic_enabled(True)
            service.drain_events()
            with patch.object(
                service, "_try_open_stream", side_effect=[stream1, stream2]
            ):
                service.start_recording()
                service.stop_recording()
                service.start_recording()
            self.assertEqual(service.state, RecordingState.RECORDING)
            self.assertEqual(service.pending_sessions, 2)

            # Old silent session finishes while the new recording is live: its
            # zero-segment notice must not interrupt or misreport the session.
            stream1._finished = True
            self.assertTrue(
                _wait_until(lambda: service.pending_sessions == 1, timeout=2.0)
            )
            events = service.drain_events()
            self.assertFalse(any(k == EVENT_ERROR for k, _ in events))
            self.assertEqual(service.state, RecordingState.RECORDING)

            # Once the second session stops and finishes (with a transcript),
            # state returns to IDLE cleanly.
            service.stop_recording()
            stream2._finished = True
            self.assertTrue(
                _wait_until(lambda: service.pending_sessions == 0, timeout=2.0)
            )
            self.assertTrue(
                _wait_until(lambda: service.state == RecordingState.IDLE, timeout=1.0)
            )
            self.assertEqual(capture.start_streaming_calls, 2)
            self.assertEqual(capture.stop_streaming_calls, 2)
            self.assertEqual(capture.disarm_calls, 0)
        finally:
            stream1._finished = True
            stream2._finished = True
            service.shutdown()

    def test_real_stream_zero_segment_session_reports_error_after_idle(self):
        cfg = AsrServiceConfig(
            stream_enabled=True,
            stream_transport="http",
            stream_http_max_workers=1,
            stream_finalize_timeout_s=2.0,
        )
        service, capture = self._make_service(cfg)
        try:
            service.set_mic_enabled(True)
            service.drain_events()
            service.start_recording()
            service.stop_recording()
            events = _drain_until(
                service,
                lambda evs: any(k == EVENT_ERROR for k, _ in evs)
                and service.pending_sessions == 0,
            )
            kinds = [k for k, _ in events]
            self.assertIn(EVENT_ERROR, kinds)
            self.assertIn(
                "did not detect speech",
                next(str(p) for k, p in events if k == EVENT_ERROR),
            )
            state_ids = [
                i
                for i, (k, p) in enumerate(events)
                if k == EVENT_STATE and p == RecordingState.IDLE
            ]
            err_ids = [i for i, (k, _) in enumerate(events) if k == EVENT_ERROR]
            self.assertTrue(state_ids and err_ids)
            self.assertLess(state_ids[-1], err_ids[-1])
        finally:
            service.shutdown()

    def test_stream_session_transcript_uses_session_language_snapshot(self):
        cfg = AsrServiceConfig(stream_enabled=True, stream_finalize_timeout_s=2.0)
        service, _capture = self._make_service(cfg)
        stream = _FakeStream(
            status="done", segments=1, finished=False, finished_on_stop=False
        )
        try:
            service.set_mic_enabled(True)
            service.drain_events()
            with patch.object(service, "_try_open_stream", return_value=stream):
                service.start_recording()
            # Language changes mid-recording; the in-flight session must keep
            # tagging its transcripts with the language it was started with.
            service.set_language("es")
            service.stop_recording()
            stream.events.append(
                {"type": "transcript", "text": "hello", "elapsed_ms": 15}
            )
            stream._finished = True
            events = _drain_until(
                service,
                lambda evs: _has_transcript(evs, "hello")
                and service.pending_sessions == 0,
            )
            payload = next(
                p for k, p in events if k == EVENT_STREAM_TRANSCRIPT
            )
            self.assertEqual(payload.language, "en")
            result = service.history[-1]
            self.assertEqual(result.language, "en")
            self.assertEqual(service.active_language, "es")
        finally:
            stream._finished = True
            service.shutdown()

    def test_batch_stop_failure_restores_idle_and_reports_error(self):
        cfg = AsrServiceConfig(stream_enabled=False)
        service, capture = self._make_service(cfg)
        try:
            service.set_mic_enabled(True)
            service.drain_events()
            service.start_recording()
            service.drain_events()
            capture.stop_error = CaptureError("device vanished")
            service.stop_recording()
            events = service.drain_events()
            self.assertEqual(
                [p for k, p in events if k == EVENT_STATE],
                [RecordingState.TRANSCRIBING, RecordingState.IDLE],
            )
            self.assertIn((EVENT_ERROR, "device vanished"), events)
            self.assertEqual(service.state, RecordingState.IDLE)
            self.assertEqual(service.pending_sessions, 0)
        finally:
            capture.stop_error = None
            service.shutdown()

    def test_stop_recording_cancels_max_duration_timer(self):
        cfg = AsrServiceConfig(
            stream_enabled=True,
            max_recording_seconds=0.2,
            stream_finalize_timeout_s=2.0,
        )
        service, _capture = self._make_service(cfg)
        stream = _FakeStream(
            status="done", segments=1, finished_on_stop=True
        )
        try:
            with patch.object(service, "_try_open_stream", return_value=stream):
                service.start_recording()
            timer = service._max_timer
            self.assertIsNotNone(timer)
            service.stop_recording()
            self.assertIsNone(service._max_timer)
            self.assertTrue(
                _wait_until(lambda: service.pending_sessions == 0, timeout=2.0)
            )
            self.assertEqual(service.state, RecordingState.IDLE)
            self.assertEqual(stream.stop_requested, True)
        finally:
            service.shutdown()

    def test_stream_session_emits_idle_before_zero_segments_error(self):
        cfg = AsrServiceConfig(
            stream_enabled=True,
            stream_transport="http",
            stream_finalize_timeout_s=3.0,
        )
        mock_asr = MagicMock()
        mock_asr.transcribe.side_effect = EmptyTranscriptError("no speech")
        svc = TranscriptionService(asr_client=mock_asr, config=cfg)

        stream = HttpChunkStreamClient(config=cfg, asr_client=mock_asr)
        stream.connect("en")
        stream.send_chunk(b"\x01\x00" * 1600)
        stream.request_stop()

        stop_ev = MagicMock()
        stop_ev.is_set.return_value = True
        svc._state = RecordingState.TRANSCRIBING
        svc._stream = stream
        svc._stream_session(stream, stop_ev)

        events = svc.drain_events()
        kinds = [k for k, _ in events]
        self.assertEqual(kinds, [EVENT_STATE, EVENT_ERROR])
        self.assertEqual(events[0][1], RecordingState.IDLE)
        self.assertIn("did not detect speech", events[1][1])


class TestWsStreamClient(unittest.TestCase):
    """Basic coverage for the WebSocket streaming transport."""

    def test_sends_binary_chunks_then_stop_and_parses_events(self):
        fake_ws = _FakeWebSocket()
        cfg = AsrServiceConfig(
            stream_connect_timeout_s=1.0,
            stream_finalize_timeout_s=2.0,
        )
        with patch(
            "src.ai_asr_ui.transport.ws_stream.websocket.create_connection",
            return_value=fake_ws,
        ):
            client = AsrStreamClient(cfg)
            try:
                client.connect("en")
                self.assertTrue(client.is_connected)
                self.assertTrue(client.send_chunk(b"\x01\x02\x03\x04"))
                self.assertTrue(client.send_chunk(b"\x05\x06"))
                client.request_stop()
                self.assertTrue(
                    _wait_until(
                        lambda: any(
                            not isinstance(data, (bytes, bytearray))
                            for _, data in list(fake_ws.sent)
                        ),
                        timeout=1.5,
                    )
                )
                import json
                import websocket as _websocket

                binary = [
                    data for opcode, data in fake_ws.sent
                    if isinstance(data, (bytes, bytearray))
                ]
                self.assertEqual(binary, [b"\x01\x02\x03\x04", b"\x05\x06"])
                binary_ops = [
                    opcode for opcode, data in fake_ws.sent
                    if isinstance(data, (bytes, bytearray))
                ]
                self.assertTrue(
                    all(op == _websocket.ABNF.OPCODE_BINARY for op in binary_ops)
                )
                text = [
                    data for _, data in fake_ws.sent
                    if isinstance(data, str)
                ]
                self.assertEqual(text, [json.dumps({"type": "stop"})])

                fake_ws.incoming.append(
                    json.dumps(
                        {
                            "type": "transcript",
                            "text": "hola",
                            "language": "en",
                            "elapsed_ms": 25,
                            "audio_seconds": 0.4,
                        }
                    )
                )
                fake_ws.incoming.append(json.dumps({"type": "done", "segments": 1}))
                self.assertTrue(client.wait_for_done(timeout=1.5))
                self.assertEqual(client.finish_status(), "done")
                events = client.poll_events()
                self.assertEqual(events[0]["type"], "transcript")
                self.assertEqual(events[0]["text"], "hola")
                self.assertEqual(events[-1]["type"], "done")
                self.assertEqual(client.segments_received, 1)
            finally:
                client.close()
                client.close()

    def test_reconnect_resets_state_and_isolates_old_connection(self):
        first_ws = _FakeWebSocket()
        second_ws = _FakeWebSocket()
        cfg = AsrServiceConfig(
            stream_connect_timeout_s=1.0,
            stream_finalize_timeout_s=2.0,
        )
        with patch(
            "src.ai_asr_ui.transport.ws_stream.websocket.create_connection",
            side_effect=[first_ws, second_ws],
        ):
            client = AsrStreamClient(cfg)
            try:
                client.connect("en")
                self.assertTrue(client.send_chunk(b"\x01\x02"))
                client.request_stop()
                self.assertTrue(
                    _wait_until(
                        lambda: any(isinstance(d, str) for _, d in list(first_ws.sent)),
                        timeout=1.5,
                    )
                )
                client.close()
                self.assertTrue(first_ws.closed)

                client.connect("es")
                self.assertTrue(client.is_connected)
                self.assertFalse(client.clean_finish)
                self.assertEqual(client.segments_received, 0)
                self.assertEqual(client.poll_events(), [])
                self.assertTrue(client.send_chunk(b"\x03\x04"))
                client.request_stop()
                self.assertTrue(
                    _wait_until(
                        lambda: any(isinstance(d, str) for _, d in list(second_ws.sent)),
                        timeout=1.5,
                    )
                )
                import json

                second_ws.incoming.append(
                    json.dumps({"type": "done", "segments": 0})
                )
                self.assertTrue(client.wait_for_done(timeout=1.5))
                self.assertEqual(client.finish_status(), "done")
                self.assertEqual(client.segments_received, 0)
            finally:
                client.close()

    def test_reconnects_on_mid_stream_drop_and_resumes_without_duplicates(self):
        """A dropped link mid-stream must reconnect and keep sending the
        queued chunks - already-sent audio is never re-sent (no duplicates),
        and chunk order is preserved across the reconnect."""
        import json as _json

        first_ws = _FakeWebSocket()
        second_ws = _FakeWebSocket()
        cfg = AsrServiceConfig(
            stream_connect_timeout_s=1.0,
            stream_finalize_timeout_s=2.0,
            retry_base_delay_s=0.01,
            retry_max_delay_s=0.02,
        )
        with patch(
            "src.ai_asr_ui.transport.ws_stream.websocket.create_connection",
            side_effect=[first_ws, second_ws],
        ):
            client = AsrStreamClient(cfg)
            try:
                client.connect("en")
                self.assertTrue(client.send_chunk(b"A"))
                self.assertTrue(
                    _wait_until(
                        lambda: any(
                            isinstance(d, (bytes, bytearray))
                            for _, d in list(first_ws.sent)
                        ),
                        timeout=1.5,
                    )
                )
                # Kill the first connection: the receiver's recv raises and the
                # sender must reconnect rather than tear the session down.
                first_ws.connected = False
                first_ws.incoming.append(RuntimeError("connection reset"))
                # Queue MORE audio while the link is down: it must survive.
                self.assertTrue(client.send_chunk(b"B"))
                self.assertTrue(client.send_chunk(b"C"))
                self.assertTrue(
                    _wait_until(lambda: client.reconnects == 1, timeout=2.0)
                )
                # B and C are delivered on the NEW socket, in order...
                self.assertTrue(
                    _wait_until(
                        lambda: any(
                            isinstance(d, (bytes, bytearray)) and d == b"C"
                            for _, d in list(second_ws.sent)
                        ),
                        timeout=2.0,
                    )
                )
                client.request_stop()
                self.assertTrue(
                    _wait_until(
                        lambda: any(isinstance(d, str) for _, d in list(second_ws.sent)),
                        timeout=1.5,
                    )
                )
                second_ws.incoming.append(
                    _json.dumps({"type": "done", "segments": 0})
                )
                self.assertTrue(client.wait_for_done(timeout=1.5))
                self.assertEqual(client.finish_status(), "done")
                # Guarantee: successfully-sent audio (A) is NEVER re-sent;
                # the queued chunks (B, C) arrive exactly once, in order.
                first_binary = [
                    d for _, d in list(first_ws.sent) if isinstance(d, (bytes, bytearray))
                ]
                second_binary = [
                    d for _, d in list(second_ws.sent) if isinstance(d, (bytes, bytearray))
                ]
                self.assertEqual(first_binary, [b"A"])
                self.assertEqual(second_binary, [b"B", b"C"])
                self.assertEqual(client.dropped_chunks, 0)
            finally:
                client.close()

    def test_zombie_receiver_from_superseded_connection_never_ends_session(self):
        """Regression for the mid-stream-drop flake: the receiver of a dead,
        already-superseded connection must NOT be allowed to end the session
        even when a stop was already delivered on the live connection. Its
        delayed error used to set _done_seen without clean_finish, racing the
        legit "done" of the live receiver and reporting "disconnected"."""
        client = AsrStreamClient(AsrServiceConfig())
        try:
            generation = client._generation
            old_ws = object()   # the dead, superseded connection
            new_ws = object()   # the live connection after reconnect
            client._ws = new_ws
            client._stop_sent = True  # stop already delivered on the new link

            # The zombie (old_ws) must be treated as "link lost" (reconnect
            # pending) so its finally does NOT set _done_seen / _running.
            self.assertTrue(
                client._flag_link_lost(generation, old_ws),
                "a superseded connection's receiver must never end the session",
            )
            # The LIVE connection's receiver, with stop already sent, is the
            # genuine final drop → "disconnected" (no reconnect).
            self.assertFalse(
                client._flag_link_lost(generation, new_ws),
                "a live connection's drop after stop is final",
            )
        finally:
            client.close()

    def test_drop_after_stop_sent_winds_down_without_reconnect(self):
        """After {"type":"stop"} was delivered, a dropped connection is final:
        the session ends as "disconnected" instead of reconnecting (a new
        connection could not deliver the pending done anyway)."""
        import json as _json

        fake_ws = _FakeWebSocket()
        cfg = AsrServiceConfig(
            stream_connect_timeout_s=1.0,
            stream_finalize_timeout_s=2.0,
        )
        with patch(
            "src.ai_asr_ui.transport.ws_stream.websocket.create_connection",
            side_effect=[fake_ws],
        ) as mock_connect:
            client = AsrStreamClient(cfg)
            try:
                client.connect("en")
                client.send_chunk(b"\x01\x02")
                client.request_stop()
                self.assertTrue(
                    _wait_until(
                        lambda: any(isinstance(d, str) for _, d in list(fake_ws.sent)),
                        timeout=1.5,
                    )
                )
                # Wait until the sender recorded the stop as delivered...
                self.assertTrue(_wait_until(lambda: client._stop_sent, timeout=1.0))
                # ...then the peer vanishes before sending "done".
                fake_ws.connected = False
                fake_ws.incoming.append(RuntimeError("peer vanished"))
                self.assertTrue(client.wait_for_done(timeout=1.5))
                self.assertEqual(client.finish_status(), "disconnected")
                self.assertEqual(client.reconnects, 0)
                self.assertEqual(mock_connect.call_count, 1)
            finally:
                client.close()

    def test_close_during_reconnect_backoff_is_prompt(self):
        """close() must interrupt a reconnect backoff sleep immediately and
        never hang; reconnect attempts stay bounded while closing."""
        first_ws = _FakeWebSocket()
        attempts = []

        def fake_create(url, **kwargs):
            attempts.append(url)
            if len(attempts) == 1:
                return first_ws
            raise OSError("backend gone")

        cfg = AsrServiceConfig(
            stream_connect_timeout_s=1.0,
            stream_finalize_timeout_s=2.0,
            # Long backoff: the sender spends most of its time asleep between
            # attempts, which close() must cut short.
            retry_base_delay_s=0.5,
            retry_max_delay_s=0.5,
            retry_max_amplification=1.0,
        )
        with patch(
            "src.ai_asr_ui.transport.ws_stream.websocket.create_connection",
            side_effect=fake_create,
        ):
            client = AsrStreamClient(cfg)
            client.connect("en")
            client.send_chunk(b"\x01\x02")
            self.assertTrue(
                _wait_until(
                    lambda: any(
                        isinstance(d, (bytes, bytearray)) for _, d in list(first_ws.sent)
                    ),
                    timeout=1.5,
                )
            )
            # Drop the link; the sender enters the (long) backoff sleep.
            first_ws.connected = False
            first_ws.incoming.append(RuntimeError("connection reset"))
            self.assertTrue(_wait_until(lambda: client._ws is None, timeout=1.5))
            start = time.monotonic()
            client.close()
            elapsed = time.monotonic() - start
            # The backoff sleep is cancellable: close() returns promptly and
            # waiters are released.
            self.assertLess(elapsed, 1.0)
            self.assertTrue(client.wait_for_done(timeout=0.5))
            self.assertFalse(client.is_connected)
            # Attempts stay bounded (no runaway reconnect storm while closing).
            self.assertLessEqual(len(attempts), 4)


if __name__ == "__main__":
    unittest.main()
