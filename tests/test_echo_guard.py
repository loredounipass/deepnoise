"""Synthetic-signal tests for the acoustic-echo / duplication guard.

These validate the DSP math deterministically (no real speakers/mic needed):
echo removal, voice preservation, no-op without echo, and DC safety.
"""

import unittest

import numpy as np

from src.ai_asr_ui.services.echo_guard import EchoSuppressor

RATE = 16_000
BLOCK = 320


def _run_blocks(sup, mic, ref):
    outs = []
    for i in range(0, mic.size - BLOCK + 1, BLOCK):
        outs.append(sup.process(mic[i:i + BLOCK], ref[i:i + BLOCK]))
    return np.concatenate(outs) if outs else np.zeros(0, dtype=np.float32)


def _corr(a, b):
    a = np.asarray(a, dtype=np.float64)
    b = np.asarray(b, dtype=np.float64)
    if a.size == 0 or b.size == 0:
        return 0.0
    a = a - a.mean()
    b = b - b.mean()
    denom = np.sqrt(np.dot(a, a) * np.dot(b, b))
    return float(np.dot(a, b) / denom) if denom > 1e-12 else 0.0


class TestEchoSuppressor(unittest.TestCase):
    def setUp(self):
        self.rng = np.random.default_rng(7)
        # 2 s of noise-like reference (broadband, easy to correlate).
        self.ref = self.rng.normal(0.0, 0.10, RATE * 2).astype(np.float32)
        self.delay = 320  # 20 ms, an exact multiple of the lag step.

    def _delayed(self, sig, lag):
        out = np.zeros_like(sig)
        out[lag:] = sig[:-lag]
        return out

    def test_no_echo_is_a_noop(self):
        # Microphone carries only unrelated content (headphones / no leakage).
        voice = self.rng.normal(0.0, 0.05, self.ref.size).astype(np.float32)
        sup = EchoSuppressor(RATE)
        out = _run_blocks(sup, voice, self.ref)
        tail = slice(6400, voice.size)
        self.assertGreater(_corr(out[tail], voice[tail]), 0.95)
        self.assertAlmostEqual(float(np.sqrt(np.mean(out[tail] ** 2))),
                               float(np.sqrt(np.mean(voice[tail] ** 2))), delta=0.01)
        self.assertLess(sup.echo_ratio, 0.2)

    def test_pure_echo_is_removed(self):
        # Microphone is purely an attenuated, delayed copy of the loopback.
        gain = 0.6
        mic = (gain * self._delayed(self.ref, self.delay)).astype(np.float32)
        sup = EchoSuppressor(RATE)
        out = _run_blocks(sup, mic, self.ref)
        tail = slice(6400, mic.size)
        # The echo is cancelled: residual energy is far below the input.
        self.assertLess(float(np.sqrt(np.mean(out[tail] ** 2))),
                        0.25 * float(np.sqrt(np.mean(mic[tail] ** 2))))
        self.assertGreater(sup.echo_ratio, 0.5)

    def test_echo_plus_voice_preserves_the_voice(self):
        # Speaker echo AND the user speaking at the same time: the echo goes,
        # the (uncorrelated) voice survives in the residual.
        gain = 0.6
        echo = gain * self._delayed(self.ref, self.delay)
        voice = self.rng.normal(0.0, 0.04, self.ref.size).astype(np.float32)
        mic = (echo + voice).astype(np.float32)
        sup = EchoSuppressor(RATE)
        out = _run_blocks(sup, mic, self.ref)
        tail = slice(6400, mic.size)
        # Voice is preserved (output tracks the voice, not the echo).
        self.assertGreater(_corr(out[tail], voice[tail]), 0.7)
        # And some energy was removed (the echo component).
        self.assertLess(float(np.sqrt(np.mean(out[tail] ** 2))),
                        float(np.sqrt(np.mean(mic[tail] ** 2))))

    def test_constant_dc_signals_are_never_suppressed(self):
        # The existing mixer tests feed constant levels; centering makes their
        # correlation degenerate, so the guard must stay a strict no-op.
        ref = np.full(RATE * 2, 0.125, dtype=np.float32)
        mic = np.full(RATE * 2, 0.25, dtype=np.float32)
        sup = EchoSuppressor(RATE)
        out = _run_blocks(sup, mic, ref)
        self.assertTrue(np.allclose(out, mic))
        self.assertLess(sup.echo_ratio, 1e-6)

    def test_reset_clears_state(self):
        sup = EchoSuppressor(RATE)
        mic = (0.6 * self._delayed(self.ref, self.delay)).astype(np.float32)
        _run_blocks(sup, mic, self.ref)
        self.assertGreater(sup.echo_ratio, 0.0)
        sup.reset()
        self.assertEqual(sup.echo_ratio, 0.0)
        self.assertEqual(sup.last_lag_samples, 0)


if __name__ == "__main__":
    unittest.main()
