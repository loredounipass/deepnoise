"""
HTTP request execution with adaptive retries for the chunk stream client.

Mixin for :class:`HttpChunkStreamClient`: close detection, cancellable backoff
waits and the single ``/asr`` upload attempt with retries.
"""


import time
from typing import Any, Optional, Tuple

from ..domain.models import (
    AsrError,
    AsrUnavailableError,
    EmptyTranscriptError,
)
from ..services.audio_segmenter import pcm16_to_wav


class _StreamRequestMixin:
    """Request / retry methods (mixed into HttpChunkStreamClient)."""

    def _is_closing(self, generation: Optional[int] = None) -> bool:
        with self._cv:
            if generation is not None and generation != self._generation:
                return True
            return self._closing or not self._running

    def _wait_or_close(self, seconds: float, generation: int) -> None:
        deadline = time.monotonic() + max(0.0, seconds)
        while time.monotonic() < deadline:
            if self._is_closing(generation):
                return
            time.sleep(min(0.05, max(0.0, deadline - time.monotonic())))

    def _transcribe_batch(
        self,
        generation: int,
        batch_seq: int,
        pcm_bytes: bytes,
        audio_seconds: float,
        language: Optional[str] = None,
    ) -> Tuple[str, Any]:
        wav_bytes = pcm16_to_wav(
            pcm_bytes,
            sample_rate_hz=self.config.sample_rate_hz,
            channels=self.config.channels,
            sample_width_bytes=self.config.sample_width_bytes,
        )
        lang = self._language if language is None else language
        max_retries = max(0, int(getattr(self.config, "stream_chunk_retries", 2)))
        attempt = 0
        while True:
            if self._is_closing(generation):
                return ("cancelled", None)
            started = time.monotonic()
            try:
                result = self._client.transcribe(
                    audio_bytes=wav_bytes,
                    language=lang,
                    audio_seconds=audio_seconds,
                    filename=f"chunk_{batch_seq}.wav",
                )
                if self._is_closing(generation):
                    return ("cancelled", None)
                self._backoff.record_success()
                self._breaker.record_success()
                # Feed the adaptive-concurrency pressure signal with the
                # observed round-trip time (wall clock, so it also covers upload
                # time and works for any result shape).
                self._pressure.observe(time.monotonic() - started)
                return ("transcript", result)
            except EmptyTranscriptError:
                return ("empty", None)
            except AsrUnavailableError as err:
                # Transient failure: teach the pressure tracker a censored
                # lower bound (the request ran at least this long) and count it
                # toward the circuit breaker, then back off adaptively.
                self._pressure.record_timeout(time.monotonic() - started)
                self._breaker.record_failure()
                if attempt < max_retries and not self._is_closing(generation):
                    attempt += 1
                    # Adaptive backoff: exponential + jitter, amplified while the
                    # backend keeps failing. ``_wait_or_close`` stays cancellable
                    # so a session close interrupts the retry sleep immediately.
                    self._backoff.record_failure()
                    self._wait_or_close(
                        self._backoff.next_delay(attempt), generation
                    )
                    continue
                return ("error", ("asr_error", str(err)))
            except AsrError as err:
                return ("error", ("asr_error", str(err)))
            except Exception as err:
                return ("error", ("transcription_failed", str(err)))
