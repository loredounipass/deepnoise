"""Unit tests for audio capture, warm lifecycle, mixing, and loopback matching."""

import io
import threading
import time
import unittest
import wave
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from src.ai_asr_ui.services.audio_capture import CaptureError, MicrophoneCapture
from src.ai_asr_ui.services.system_audio import (
    MixedAudioCapture,
    SystemAudioLoopback,
    _PcmFifo,
    _fit,
    _peak_safe_mix,
)


def _wait_until(predicate, timeout=2.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.005)
    return bool(predicate())


def _wav_info(wav_bytes: bytes):
    with wave.open(io.BytesIO(wav_bytes), "rb") as wf:
        frames = wf.readframes(wf.getnframes())
        return wf.getnchannels(), wf.getsampwidth(), wf.getframerate(), frames


class _FakeInputStream:
    instances = []

    def __init__(
        self,
        samplerate=None,
        channels=None,
        dtype=None,
        device=None,
        callback=None,
        blocksize=None,
        **kwargs,
    ):
        self.samplerate = samplerate
        self.channels = channels
        self.dtype = dtype
        self.device = device
        self.callback = callback
        self.blocksize = blocksize
        self.started = False
        self.stopped = False
        self.closed = False
        _FakeInputStream.instances.append(self)

    def start(self):
        self.started = True

    def stop(self):
        self.stopped = True

    def close(self):
        self.closed = True

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb):
        self.stop()
        self.close()


class TestPcmFifoAndMixingHelpers(unittest.TestCase):
    def test_pcm_fifo_ordering_partial_reads_zero_pad_and_cap(self):
        fifo = _PcmFifo(max_samples=10)
        self.assertEqual(fifo.available, 0)
        self.assertTrue(np.allclose(fifo.read(4), np.zeros(4, dtype=np.float32)))

        fifo.push(np.array([1, 2, 3], dtype=np.float32))
        fifo.push(np.array([4, 5, 6], dtype=np.float32))
        self.assertEqual(fifo.available, 6)
        self.assertTrue(np.allclose(fifo.read(4), [1, 2, 3, 4]))
        self.assertEqual(fifo.available, 2)
        self.assertTrue(np.allclose(fifo.read(4), [5, 6, 0, 0]))
        self.assertEqual(fifo.available, 0)

        for base in (0, 4, 8, 12):
            fifo.push(np.arange(base, base + 4, dtype=np.float32))
        # Capped at the 10 newest samples (whole oldest blocks dropped).
        self.assertLessEqual(fifo.available, 10)
        data = fifo.read(fifo.available)
        self.assertTrue(np.allclose(data, np.arange(data.size, dtype=np.float32) + (16 - data.size)))
        fifo.clear()
        self.assertEqual(fifo.available, 0)

    def test_fit_pads_and_trims_exactly(self):
        arr = np.array([0.1, 0.2, 0.3], dtype=np.float32)
        trimmed = _fit(arr, 2)
        self.assertEqual(trimmed.size, 2)
        self.assertTrue(np.allclose(trimmed, [0.1, 0.2]))
        padded = _fit(arr, 5)
        self.assertEqual(padded.size, 5)
        self.assertTrue(np.allclose(padded, [0.1, 0.2, 0.3, 0.0, 0.0]))

    def test_peak_safe_mix_scales_only_on_overflow_without_limiting(self):
        mic = np.array([0.6, -0.7], dtype=np.float32)
        sysb = np.array([0.3, -0.4], dtype=np.float32)
        mixed = _peak_safe_mix(mic, sysb)
        self.assertLessEqual(float(np.max(np.abs(mixed))), 1.0)
        self.assertAlmostEqual(float(np.max(np.abs(mixed))), 0.999, places=5)
        # Linear scaling preserves the waveform ratio between samples.
        self.assertAlmostEqual(
            float(mixed[0] / mixed[1]), 0.9 / -1.1, places=5
        )

        quiet_mic = np.array([0.2, -0.1], dtype=np.float32)
        quiet_sys = np.array([0.1, 0.05], dtype=np.float32)
        quiet_mixed = _peak_safe_mix(quiet_mic, quiet_sys)
        self.assertTrue(np.allclose(quiet_mixed, [0.3, -0.05]))

        mic_only = _peak_safe_mix(quiet_mic, None)
        self.assertTrue(np.allclose(mic_only, quiet_mic))


class TestLoopbackDeviceMatching(unittest.TestCase):
    class _FakePa:
        def __init__(self, devices, default_idx):
            self.devices = devices
            self.default_idx = default_idx

        def get_host_api_info_by_type(self, api_type):
            return {"defaultOutputDevice": self.default_idx}

        def get_device_info_by_index(self, idx):
            return self.devices[idx]

        def get_device_count(self):
            return len(self.devices)

    def _devices(self):
        return [
            {
                "name": "Altavoz/Auricular (Realtek High Definition Audio)",
                "isLoopbackDevice": False,
                "maxInputChannels": 0,
                "defaultSampleRate": 48000,
            },
            {
                "name": "CABLE Input (VB-Audio Virtual Cable) [Loopback]",
                "isLoopbackDevice": True,
                "maxInputChannels": 2,
                "defaultSampleRate": 48000,
            },
            {
                "name": "Altavoz/Auricular (Realtek High Definition Audio) [Loopback]",
                "isLoopbackDevice": True,
                "maxInputChannels": 2,
                "defaultSampleRate": 48000,
            },
            {
                "name": "FxSound [Loopback]",
                "isLoopbackDevice": True,
                "maxInputChannels": 2,
                "defaultSampleRate": 48000,
            },
        ]

    def test_normalizes_names_and_scores_exact_match_highest(self):
        self.assertEqual(
            SystemAudioLoopback._normalize_device_name(
                "Altavoz/Auricular (Realtek) [Loopback]"
            ),
            "altavoz auricular realtek",
        )
        default = SystemAudioLoopback._normalize_device_name(
            "Altavoz/Auricular (Realtek High Definition Audio)"
        )
        exact = SystemAudioLoopback._name_match_score(default, default)
        partial = SystemAudioLoopback._name_match_score(
            default, "altavoz auricular realtek"
        )
        unrelated = SystemAudioLoopback._name_match_score(default, "cable input")
        self.assertGreater(exact, partial)
        self.assertGreater(partial, unrelated)

    def test_find_loopback_picks_endpoint_matching_default_output(self):
        lb = SystemAudioLoopback()
        lb._pa = self._FakePa(self._devices(), 0)
        lb._pa_module = SimpleNamespace(paWASAPI=2)
        idx, rate, ch, name = lb._find_loopback()
        self.assertEqual(idx, 2)
        self.assertEqual(rate, 48000)
        self.assertEqual(ch, 2)
        self.assertIn("Realtek", name)

    def test_find_loopback_falls_back_to_any_loopback_or_raises(self):
        devices = [
            {"name": "Speakers (Unknown)", "isLoopbackDevice": False,
             "maxInputChannels": 0, "defaultSampleRate": 48000},
            {"name": "Some Loopback [Loopback]", "isLoopbackDevice": True,
             "maxInputChannels": 2, "defaultSampleRate": 44100},
        ]
        lb = SystemAudioLoopback()
        lb._pa = self._FakePa(devices, 0)
        lb._pa_module = SimpleNamespace(paWASAPI=2)
        idx, rate, _ch, _name = lb._find_loopback()
        self.assertEqual(idx, 1)
        self.assertEqual(rate, 44100)

        lb2 = SystemAudioLoopback()
        lb2._pa = self._FakePa(devices[:1], 0)
        lb2._pa_module = SimpleNamespace(paWASAPI=2)
        with self.assertRaises(CaptureError):
            lb2._find_loopback()


class TestMicrophoneCapture(unittest.TestCase):
    def setUp(self):
        _FakeInputStream.instances.clear()

    def test_warm_arm_start_streaming_and_disarm_lifecycle(self):
        cap = MicrophoneCapture()
        with patch(
            "src.ai_asr_ui.services.audio_capture.sd.query_devices",
            return_value={"default_samplerate": 48000},
        ), patch(
            "src.ai_asr_ui.services.audio_capture.sd.InputStream",
            side_effect=lambda **kw: _FakeInputStream(**kw),
        ), patch.object(cap, "check_access") as check:
            cap.arm()
            self.assertTrue(cap.is_armed)
            self.assertEqual(len(_FakeInputStream.instances), 1)
            stream = _FakeInputStream.instances[0]
            self.assertTrue(stream.started)
            self.assertEqual(stream.samplerate, 48000)
            self.assertEqual(check.call_count, 1)

            # Re-arming reuses the open stream without probing again.
            cap.arm()
            self.assertEqual(len(_FakeInputStream.instances), 1)
            self.assertEqual(check.call_count, 1)

            seg = MagicMock()
            seg.chunks_emitted = 2
            cap.start_streaming(seg)
            self.assertEqual(len(_FakeInputStream.instances), 1)
            self.assertEqual(check.call_count, 1)
            self.assertEqual(seg.capture_rate, 48000)
            seg.reset.assert_called_once()
            self.assertTrue(cap.is_streaming)
            self.assertTrue(cap.is_recording)

            # Anti-phase stereo channels are polarity-aligned instead of
            # cancelling each other to silence.
            block = np.array([[0.5, -0.5]] * 320, dtype=np.float32)
            stream.callback(block, 320, None, None)
            seg.feed.assert_called_once()
            fed = seg.feed.call_args[0][0]
            self.assertEqual(fed.shape, (320,))
            self.assertAlmostEqual(float(fed[0]), 0.5)

            emitted = cap.stop_streaming()
            self.assertEqual(emitted, 2)
            seg.flush.assert_called_once()
            # Warm stop keeps the input stream open for an instant restart.
            self.assertFalse(stream.stopped)
            self.assertTrue(cap.is_armed)

            cap.disarm()
            self.assertTrue(stream.stopped)
            self.assertTrue(stream.closed)
            self.assertFalse(cap.is_armed)

    def test_cold_batch_capture_records_mono_and_encodes_wav(self):
        cap = MicrophoneCapture()
        with patch(
            "src.ai_asr_ui.services.audio_capture.sd.query_devices",
            return_value={"default_samplerate": 48000},
        ), patch(
            "src.ai_asr_ui.services.audio_capture.sd.InputStream",
            side_effect=lambda **kw: _FakeInputStream(**kw),
        ), patch.object(cap, "check_access") as check:
            cap.start()
            self.assertEqual(check.call_count, 1)
            stream = _FakeInputStream.instances[0]
            block = np.full((320, 2), 0.001, dtype=np.float32)
            for _ in range(4):
                stream.callback(block, 320, None, None)
            chunk = cap.stop()
            self.assertEqual(check.call_count, 1)
            self.assertTrue(stream.stopped)
            self.assertTrue(stream.closed)
            self.assertFalse(cap.is_recording)
            self.assertEqual(chunk.sample_rate_hz, 16000)
            self.assertGreater(chunk.duration_seconds, 0.0)
            with wave.open(io.BytesIO(chunk.data), "rb") as wf:
                self.assertEqual(wf.getframerate(), 16000)
                self.assertEqual(wf.getnchannels(), 1)
                self.assertEqual(wf.getsampwidth(), 2)
                # 1280 frames captured at the native 48 kHz -> 427 @ 16 kHz.
                self.assertEqual(wf.getnframes(), 427)

    def test_warm_idle_callbacks_track_ambient_rms_only(self):
        cap = MicrophoneCapture()
        cap._warm = True
        cap._stream = MagicMock()
        cap._recording = False
        rng = np.random.default_rng(4)
        for _ in range(25):
            block = rng.normal(0.0, 0.002, 320).astype(np.float32)
            cap._callback(block, 320, None, None)
        self.assertEqual(cap._frames, [])
        self.assertGreater(cap.ambient_rms, 0.0012)
        self.assertLess(cap.ambient_rms, 0.0025)

    def test_encode_wav_fixes_extreme_levels_and_resamples_duration(self):
        t16 = np.arange(16000, dtype=np.float64) / 16000.0
        quiet = (0.001 * np.sin(2 * np.pi * 440 * t16)).astype(np.float32)
        cap = MicrophoneCapture()
        wav = cap._encode_wav(quiet)
        _ch, _width, rate, frames = _wav_info(wav)
        self.assertEqual(rate, 16000)
        pcm = np.frombuffer(frames, dtype=np.int16).astype(np.float64) / 32767.0
        rms = float(np.sqrt(np.mean(pcm * pcm)))
        self.assertAlmostEqual(rms, 0.1, delta=0.02)
        self.assertLessEqual(float(np.max(np.abs(pcm))), 1.0)

        loud = (0.9 * np.sin(2 * np.pi * 440 * t16)).astype(np.float32)
        _c, _w, _r, loud_frames = _wav_info(cap._encode_wav(loud))
        loud_pcm = (
            np.frombuffer(loud_frames, dtype=np.int16).astype(np.float64) / 32767.0
        )
        self.assertLessEqual(int(np.max(np.abs(np.frombuffer(loud_frames, dtype=np.int16)))), 32767)
        self.assertGreater(float(np.sqrt(np.mean(loud_pcm * loud_pcm))), 0.5)

        # 1 s at 48 kHz resamples to exactly 1 s (16000 frames) at 16 kHz.
        cap48 = MicrophoneCapture()
        cap48._capture_rate = 48000
        t48 = np.arange(48000, dtype=np.float64) / 48000.0
        signal48 = (0.2 * np.sin(2 * np.pi * 440 * t48)).astype(np.float32)
        _c, _w, rate, frames = _wav_info(cap48._encode_wav(signal48))
        self.assertEqual(rate, 16000)
        self.assertEqual(len(frames), 16000 * 2)


class _FakeLoopback:
    def __init__(self, rate=48000):
        self.rate = rate
        self.fifo = _PcmFifo()
        self.running = True

    @property
    def is_running(self):
        return self.running


class TestMixedAudioCapture(unittest.TestCase):
    def test_warm_lifecycle_reuses_single_mixer_and_cleans_up(self):
        cap = MixedAudioCapture(capture_system=True)
        cap.check_access = MagicMock()
        fake_mic_stream = MagicMock()

        def fake_open_mic():
            cap._capture_rate = 48000
            cap._stream = fake_mic_stream

        cap._open_mic = MagicMock(side_effect=fake_open_mic)
        cap._open_loopback = MagicMock(return_value=False)
        try:
            cap.arm()
            self.assertTrue(cap.is_armed)
            thread1 = cap._mixer_thread
            self.assertIsNotNone(thread1)
            self.assertTrue(thread1.is_alive())

            cap.arm()
            self.assertIs(cap._mixer_thread, thread1)
            cap._open_mic.assert_called_once()
            cap.check_access.assert_called_once()

            cap.disarm()
            self.assertFalse(cap.is_armed)
            self.assertFalse(thread1.is_alive())
            fake_mic_stream.stop.assert_called_once()
            fake_mic_stream.close.assert_called_once()
            # Idempotent second disarm is a no-op.
            cap.disarm()
            fake_mic_stream.stop.assert_called_once()
        finally:
            cap.cancel()

    def test_arm_start_failure_closes_partially_opened_streams(self):
        cap = MixedAudioCapture(capture_system=False)
        cap.check_access = MagicMock()
        fake_mic = MagicMock()

        def fake_open_mic():
            cap._capture_rate = 48000
            cap._stream = fake_mic

        cap._open_mic = MagicMock(side_effect=fake_open_mic)
        cap._open_loopback = MagicMock(return_value=False)

        class FailingThread:
            def __init__(self, *args, **kwargs):
                pass

            def start(self):
                raise RuntimeError("cannot spawn mixer")

            def is_alive(self):
                return False

        with patch(
            "src.ai_asr_ui.services.system_audio.mixer.threading.Thread",
            FailingThread,
        ):
            with self.assertRaisesRegex(RuntimeError, "cannot spawn mixer"):
                cap.arm()
        self.assertFalse(cap.is_armed)
        self.assertIsNone(cap._stream)
        fake_mic.stop.assert_called_once()
        fake_mic.close.assert_called_once()
        self.assertIsNone(cap._mixer_thread)
        self.assertIsNone(cap._mixer_stop)

    def test_mic_is_armed_requires_live_stream(self):
        cap = MicrophoneCapture()
        cap._warm = True
        cap._stream = None
        self.assertFalse(cap.is_armed)
        cap._stream = MagicMock()
        self.assertTrue(cap.is_armed)

    def test_arm_failure_is_clean_and_does_not_mark_armed(self):
        cap = MixedAudioCapture()
        cap.check_access = MagicMock(side_effect=CaptureError("no mic"))
        cap._close_streams = MagicMock()
        with self.assertRaises(CaptureError):
            cap.arm()
        self.assertFalse(cap.is_armed)
        self.assertIsNone(cap._mixer_thread)
        self.assertIsNone(cap._mixer_stop)

    def test_mixer_resamples_and_mixes_mic_plus_loopback_then_mic_only(self):
        cap = MixedAudioCapture(capture_system=True)
        cap._capture_rate = 48000
        cap._warm = True

        def run_once(mic_level, sys_level):
            cap._mic_fifo.clear()
            if cap._loopback is not None:
                cap._loopback.fifo.clear()
            # Prime buffer: 3 ticks of 20 ms at 48 kHz (60 ms).
            cap._mic_fifo.push(np.full(960 * 3, mic_level, dtype=np.float32))
            if sys_level is not None:
                cap._loopback.fifo.push(
                    np.full(960 * 3, sys_level, dtype=np.float32)
                )
            seg = MagicMock()
            cap._segmenter = seg
            cap._recording = True
            cap._streaming = True
            stop_ev = threading.Event()
            cap._mixer_stop = stop_ev
            thread = threading.Thread(
                target=cap._mixer_loop, args=(stop_ev,), daemon=True
            )
            thread.start()
            try:
                self.assertTrue(_wait_until(lambda: seg.feed.called, timeout=1.0))
            finally:
                stop_ev.set()
                thread.join(timeout=1.0)
                cap._mixer_stop = None
            self.assertFalse(thread.is_alive())
            self.assertEqual(seg.feed.call_count, 1)
            return seg.feed.call_args[0][0]

        lb = _FakeLoopback(48000)
        cap._loopback = lb
        mixed = run_once(0.25, 0.125)
        self.assertEqual(mixed.shape, (320,))
        # Continuous streaming filter: no boundary transient at all.
        self.assertTrue(np.allclose(mixed, 0.375, atol=1e-5))

        # Loopback unavailable -> mic-only stream with the same tick shape.
        lb.running = False
        mic_only = run_once(0.25, None)
        self.assertEqual(mic_only.shape, (320,))
        self.assertTrue(np.allclose(mic_only, 0.25, atol=1e-5))

    def test_mixer_ignores_idle_loopback_and_mixes_when_system_audio_resumes(self):
        # WASAPI loopback stops delivering blocks while the output endpoint is
        # idle and may resume later in the same recording. The mixer must keep
        # microphone ticks flowing (never freeze) and mix loopback again as
        # soon as system audio arrives.
        cap = MixedAudioCapture(capture_system=True)
        cap._capture_rate = 48000
        cap._warm = True
        lb = _FakeLoopback(48000)
        cap._loopback = lb
        cap._loopback_error = ""

        # 2 s of microphone audio; catch-up consumes the startup backlog fast.
        cap._mic_fifo.push(np.full(48000 * 2, 0.25, dtype=np.float32))
        # Initial 60 ms loopback cushion (3 ticks @ 48 kHz = 960 samples/tick).
        lb.fifo.push(np.full(960 * 3, 0.125, dtype=np.float32))

        seg = MagicMock()
        cap._segmenter = seg
        cap._recording = True
        cap._streaming = True
        stop_ev = threading.Event()
        cap._mixer_stop = stop_ev
        thread = threading.Thread(
            target=cap._mixer_loop, args=(stop_ev,), daemon=True
        )
        thread.start()
        try:
            self.assertTrue(_wait_until(lambda: seg.feed.called, timeout=1.0))
            first = seg.feed.call_args_list[0][0][0]
            self.assertEqual(first.shape, (320,))
            self.assertTrue(np.allclose(first, 0.375, atol=1e-5))

            # The output endpoint is now idle: loopback stops delivering.
            lb.fifo.clear()
            # A few loopback samples may already be buffered in the resampler;
            # wait until the mixer has demonstrably fallen back to mic-only.
            self.assertTrue(
                _wait_until(
                    lambda: any(
                        np.allclose(c[0][0], 0.25, atol=1e-5)
                        for c in seg.feed.call_args_list
                    ),
                    timeout=1.0,
                )
            )
            first_mic_only = next(
                i
                for i, c in enumerate(seg.feed.call_args_list)
                if np.allclose(c[0][0], 0.25, atol=1e-5)
            )
            # Microphone ticks must keep flowing; no frozen mixer, no error for
            # an endpoint that is merely silent.
            for call in seg.feed.call_args_list[first_mic_only:]:
                arr = call[0][0]
                self.assertEqual(arr.shape, (320,))
                self.assertTrue(np.allclose(arr, 0.25, atol=1e-5))
            self.assertEqual(cap.loopback_error, "")

            # System audio resumes later in the same recording.
            lb.fifo.push(np.full(960 * 3, 0.125, dtype=np.float32))
            self.assertTrue(
                _wait_until(
                    lambda: any(
                        np.allclose(c[0][0], 0.375, atol=1e-5)
                        for c in seg.feed.call_args_list[1:]
                    ),
                    timeout=1.0,
                )
            )
        finally:
            stop_ev.set()
            thread.join(timeout=1.0)
            cap._mixer_stop = None

    def test_echo_guard_wiring_and_helper(self):
        # Config switch controls whether the guard exists at all.
        cap_on = MixedAudioCapture(capture_system=True, echo_suppression=True)
        cap_off = MixedAudioCapture(capture_system=True, echo_suppression=False)
        self.assertIsNotNone(cap_on._echo_guard)
        self.assertIsNone(cap_off._echo_guard)
        self.assertEqual(cap_off.echo_ratio, 0.0)

        # The helper cancels a synthetic lag-0 echo of the loopback reference.
        rng = np.random.default_rng(3)
        ref = rng.normal(0, 0.10, 320).astype(np.float32)
        voice = rng.normal(0, 0.02, 320).astype(np.float32)
        mic = (0.6 * ref + voice).astype(np.float32)
        cleaned = cap_on._apply_echo_guard(mic, ref)
        self.assertEqual(cleaned.shape, mic.shape)
        self.assertLess(
            float(np.sqrt(np.mean(cleaned.astype(np.float64) ** 2))),
            float(np.sqrt(np.mean(mic.astype(np.float64) ** 2))),
        )
        # Without a loopback reference the mic passes through untouched.
        self.assertTrue(np.array_equal(cap_on._apply_echo_guard(mic, None), mic))
        # With the guard disabled the helper is also a passthrough.
        self.assertTrue(np.array_equal(cap_off._apply_echo_guard(mic, ref), mic))

    def test_loopback_unavailable_degrades_to_mic_only_description(self):
        cap = MixedAudioCapture(capture_system=True)
        self.assertEqual(cap.describe(), "microphone only")
        cap._loopback_error = "device busy"
        self.assertEqual(
            cap.describe(), "microphone only (loopback unavailable: device busy)"
        )
        cap._loopback_error = ""
        cap.capture_system = False
        self.assertEqual(cap.describe(), "microphone only (system capture disabled)")

    def test_mixer_drains_buffered_tail_on_stop_streaming(self):
        cap = MixedAudioCapture(capture_system=False)
        cap._capture_rate = 48000
        cap._warm = True
        seg = MagicMock()
        seg.chunks_emitted = 0
        stop_ev = threading.Event()
        cap._segmenter = seg
        cap._streaming = True
        cap._recording = True
        cap._mic_fifo.push(np.full(960 * 3, 0.25, dtype=np.float32))
        cap._mixer_stop = stop_ev
        thread = threading.Thread(
            target=cap._mixer_loop, args=(stop_ev,), daemon=True
        )
        thread.start()
        try:
            self.assertTrue(_wait_until(lambda: seg.feed.called, timeout=1.0))
            cap.stop_streaming()
            # All complete buffered ticks were delivered before the flush.
            self.assertEqual(seg.feed.call_count, 2)
            for call in seg.feed.call_args_list:
                self.assertEqual(call[0][0].shape, (320,))
                self.assertTrue(np.allclose(call[0][0], 0.25, atol=1e-5))
            seg.flush.assert_called_once()
            self.assertFalse(cap.is_recording)
        finally:
            stop_ev.set()
            thread.join(timeout=1.0)
            cap._mixer_stop = None

    def test_stop_guards_and_encode_wav(self):
        cap = MixedAudioCapture(capture_system=False)
        with self.assertRaises(CaptureError):
            cap.stop()
        with self.assertRaises(CaptureError):
            cap.stop_streaming()
        signal = np.zeros(3200, dtype=np.float32)
        wav = cap._encode_wav(signal)
        _c, _w, rate, frames = _wav_info(wav)
        self.assertEqual(rate, 16000)
        self.assertEqual(len(frames), 3200 * 2)


if __name__ == "__main__":
    unittest.main()
