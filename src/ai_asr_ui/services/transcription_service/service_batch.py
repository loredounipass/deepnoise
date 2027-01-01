"""Batch (non-streaming) transcription methods of the service.

Mixin for :class:`TranscriptionService`: adaptive-retry upload of a whole
recorded chunk to ``/asr`` and transcript-history bookkeeping.
"""

import time
from typing import Optional, Tuple

from ...domain.models import (
    AsrError,
    AsrUnavailableError,
    EmptyTranscriptError,
    RecordingChunk,
    TranscriptResult,
)
from ...textutils.transcript_quality import sanitize_transcript_text
from .events import EVENT_ERROR, EVENT_TRANSCRIPT

class _BatchTranscriptionMixin:
    """Batch upload / retry methods (mixed into TranscriptionService)."""

    def _wait_batch_backoff(self, seconds: float) -> bool:
        """Sleeps up to ``seconds`` in small steps.

        Returns ``True`` if shutdown intervened (so the caller can abandon the
        retry instead of holding a worker thread through a long backoff).
        """
        deadline = time.monotonic() + max(0.0, seconds)
        while time.monotonic() < deadline:
            if self._is_shutting_down():
                return True
            time.sleep(min(0.25, max(0.0, deadline - time.monotonic())))
        return self._is_shutting_down()

    def _transcribe_with_batch_retry(
        self, chunk: RecordingChunk, language: str
    ) -> Tuple[Optional[TranscriptResult], Optional[str]]:
        """Uploads a batch chunk, retrying transient failures with adaptive backoff.

        Returns ``(result, error_message)`` with exactly one side ``None``. Only
        :class:`AsrUnavailableError` (connectivity / 5xx / timeout) is retried;
        rejections and empty audio are terminal. Interrupted by shutdown.
        """
        max_retries = max(0, int(getattr(self.config, "batch_chunk_retries", 2)))
        attempt = 0
        last_error: Optional[AsrError] = None
        while True:
            if self._is_shutting_down():
                return None, None
            try:
                result = self._client.transcribe(
                    audio_bytes=chunk.data,
                    language=language,
                    audio_seconds=chunk.duration_seconds,
                )
                self._batch_backoff.record_success()
                return result, None
            except EmptyTranscriptError:
                return None, "Whisper did not detect speech in this recording."
            except AsrUnavailableError as err:
                last_error = err
                self._batch_backoff.record_failure()
                if attempt >= max_retries:
                    break
                attempt += 1
                if self._wait_batch_backoff(self._batch_backoff.next_delay(attempt)):
                    return None, None  # shutdown interrupted the backoff
                continue
            except AsrError as err:
                return None, str(err)
            except Exception as err:  # defensive: never crash the worker silently
                return None, f"Unexpected error during transcription: {err}"
        return None, str(last_error) if last_error else "Transcription failed."

    def _transcribe_batch_worker(self, chunk: RecordingChunk, language: str):
        """Worker: uploads a batch chunk, emits result/error, updates state."""
        result: Optional[TranscriptResult] = None
        error_message: Optional[str] = None
        with self._lock:
            shutting_down = self._shutting_down
        if shutting_down:
            with self._lock:
                self._pending_batches = max(0, self._pending_batches - 1)
                self._publish_state_locked()
            return
        if chunk.is_empty:
            error_message = "No audio was captured. Try recording again."
        else:
            result, error_message = self._transcribe_with_batch_retry(chunk, language)

        if result is not None:
            cleaned = sanitize_transcript_text(result.text)
            if not cleaned:
                result = None
                error_message = "Whisper did not detect speech in this recording."
            else:
                if cleaned != result.text:
                    result = TranscriptResult(
                        text=cleaned,
                        language=result.language,
                        elapsed_ms=result.elapsed_ms,
                        audio_seconds=result.audio_seconds,
                    )
                with self._lock:
                    self._append_history_locked(result)

        with self._lock:
            self._pending_batches = max(0, self._pending_batches - 1)
            self._publish_state_locked()
            shutting_down = self._shutting_down
        if shutting_down:
            return
        if error_message is not None:
            self._emit(EVENT_ERROR, error_message)
        elif result is not None:
            self._emit(EVENT_TRANSCRIPT, result)

    def _append_history_locked(self, result: TranscriptResult):
        self._transcript_history.append(result)
        cap = self.config.max_history_items
        if cap > 0 and len(self._transcript_history) > cap:
            del self._transcript_history[: len(self._transcript_history) - cap]
