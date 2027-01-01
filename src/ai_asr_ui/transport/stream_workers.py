"""
Ordered worker-dispatch methods for the HTTP chunk stream client.

Mixin for :class:`HttpChunkStreamClient`: adaptive concurrency target, batch
acquisition / circuit-breaker gate, the worker loop, batch coalescing and
ordered outcome emission.
"""


from typing import Any, Optional, Tuple

from ..domain.models import TranscriptResult


class _StreamWorkersMixin:
    """Worker dispatch / batching methods (mixed into HttpChunkStreamClient)."""

    # ADAPTIVE PARALLELISM TARGET FROM QUEUE DEPTH + OBSERVED LATENCY.
    def _compute_desired_workers(self, backlog: int) -> int:
        max_workers = max(1, int(getattr(self.config, "stream_http_max_workers", 4)))
        if max_workers == 1:
            return 1
        if backlog <= 0:
            return max_workers
        slow_s = max(0.1, float(getattr(self.config, "stream_slow_latency_s", 30.0)))
        ewma_s = self._pressure.ewma_s
        if ewma_s <= 0.0 or ewma_s <= slow_s:
            return max_workers
        if backlog <= 1:
            return 1
        return max(1, min(max_workers, int(max_workers * slow_s / ewma_s)))


    # WAITS UNTIL A BATCH MAY BE DISPATCHED; RETURNS THE BATCH OR NONE.
    def _acquire_batch(
        self, generation: int
    ) -> Optional[Tuple[int, bytes, float, int, str]]:
        while True:
            probe = False
            with self._cv:
                if (
                    generation != self._generation
                    or self._closing
                    or self._done_emitted
                    or not self._running
                ):
                    return None
                if not self._pending:
                    self._cv.wait()
                    continue
                self._desired_workers = self._compute_desired_workers(
                    len(self._pending)
                )
                if (
                    self._in_flight < self._desired_workers
                    and (self._stop_requested or self._breaker.allow_dispatch())
                ):
                    batch = self._take_batch_locked()
                    self._in_flight += 1
                    return batch
                if not self._stop_requested:
                    probe = self._breaker.try_begin_probe()
                if not probe:
                    self._cv.wait(0.25)
                    continue
            try:
                healthy = bool(self._breaker_health())
            except Exception:
                healthy = False
            self._breaker.finish_probe(healthy)
            with self._cv:
                self._cv.notify_all()


    # RUNS THE WORKER LOOP: ACQUIRE, TRANSCRIBE, EMIT ORDERED OUTCOMES.
    def _worker_loop(self, generation: int) -> None:
        try:
            while True:
                batch = self._acquire_batch(generation)
                if batch is None:
                    return
                seq, pcm, duration, chunk_count, language = batch
                outcome: Optional[Tuple[str, Any]] = None
                try:
                    outcome = self._transcribe_batch(
                        generation, seq, pcm, duration, language
                    )
                except Exception as err:
                    outcome = ("error", ("transcription_failed", str(err)))
                finally:
                    with self._cv:
                        if generation == self._generation:
                            self._in_flight = max(0, self._in_flight - 1)
                        self._cv.notify_all()
                if outcome is None:
                    return
                with self._cv:
                    if (
                        generation != self._generation
                        or self._closing
                        or self._done_emitted
                    ):
                        return
                    self._outcomes[seq] = (outcome, chunk_count)
                    self._drain_outcomes_locked()
                    self._maybe_finish_locked()
                    self._cv.notify_all()
        except BaseException:
            with self._cv:
                if generation == self._generation:
                    self._maybe_finish_locked()
                self._cv.notify_all()
            raise


    # TAKES THE NEXT BATCH FROM THE PENDING QUEUE, COALESCING WHEN BUSY.
    def _take_batch_locked(self) -> Tuple[int, bytes, float, int, str]:
        first_pcm, first_dur = self._pending.popleft()
        parts = [first_pcm]
        duration = first_dur
        chunk_count = 1
        worker_count = max(1, len(self._workers))
        if self._in_flight + 1 >= worker_count:
            batch_seconds = min(
                max(1.0, float(getattr(self.config, "stream_batch_max_seconds", 24.0))),
                max(1.0, float(getattr(self.config, "asr_max_audio_seconds", 28.0))),
            )
            max_bytes = int(batch_seconds * self._bytes_per_second)
            total = len(first_pcm)
            while self._pending:
                next_pcm, next_dur = self._pending[0]
                if total + len(next_pcm) > max_bytes:
                    break
                self._pending.popleft()
                parts.append(next_pcm)
                total += len(next_pcm)
                duration += next_dur
                chunk_count += 1
        pcm = first_pcm if chunk_count == 1 else b"".join(parts)
        seq = self._next_batch_seq
        self._next_batch_seq += 1
        return seq, pcm, duration, chunk_count, self._language


    # EMITS ORDERED OUTCOMES FROM THE COMPLETED-BATCH MAP.
    def _drain_outcomes_locked(self) -> None:
        while self._next_emit_seq in self._outcomes:
            (kind, payload), chunk_count = self._outcomes.pop(self._next_emit_seq)
            self._next_emit_seq += 1
            self._emitted_chunks += chunk_count
            if kind == "transcript":
                result: TranscriptResult = payload
                text = self._sanitizer.clean(result.text or "")
                if text:
                    self.segments_received += 1
                    self._events.put(
                        {
                            "type": "transcript",
                            "segment": self.segments_received,
                            "text": text,
                            "elapsed_ms": result.elapsed_ms,
                            "language": result.language,
                            "audio_seconds": result.audio_seconds,
                            "final": False,
                        }
                    )
            elif kind == "error":
                code, message = payload
                self._had_error = True
                self.last_error_code = code
                self.last_error_message = message
                self._events.put({"type": "error", "code": code, "message": message})