"""
Ordered worker-dispatch methods for the HTTP chunk stream client.

Mixin for :class:`HttpChunkStreamClient`: adaptive concurrency target, batch
acquisition / circuit-breaker gate, the worker loop, batch coalescing and
ordered outcome emission.
"""


from typing import Optional, Tuple

from ..domain.models import TranscriptResult


class _StreamWorkersMixin:
    """Worker dispatch / batching methods (mixed into HttpChunkStreamClient)."""

    def _compute_desired_workers(self, backlog: int) -> int:
        """Adaptive parallelism target from queue depth + observed latency.

        Pure and deterministic (reads only ``backlog`` and the pressure EWMA):

        * No latency samples yet, or a healthy backend (EWMA at or below
          ``stream_slow_latency_s``): use the full configured pool, so a backlog
          is drained at maximum parallelism.
        * Pressured backend: scale the pool down proportionally (never below 1)
          so in-flight requests stop piling onto a struggling server. A tiny
          backlog (<= 1 queued chunk) needs only a single worker anyway.

        Chunks are never dropped by throttling: gated workers simply keep them
        in ``_pending`` until capacity returns.
        """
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

    def _acquire_batch(
        self, generation: int
    ) -> Optional[Tuple[int, bytes, float, int, str]]:
        """Waits until a batch may be dispatched; returns the batch or None.

        Runs the adaptive-concurrency gate and the circuit-breaker gate. The
        batch is taken under ``self._cv`` (so the take is atomic with the
        gate check), while the ``/health`` probe - when the breaker cooldown
        has elapsed - runs OUTSIDE the lock so queued chunks and the other
        workers are never blocked by the probe's network I/O. Returns None when
        this worker must exit (close / generation change / session done).
        """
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
                # Recompute the concurrency target from the current backlog and
                # the latest observed backend latency (cheap; runs under the lock).
                self._desired_workers = self._compute_desired_workers(
                    len(self._pending)
                )
                if (
                    self._in_flight < self._desired_workers
                    # Never let an open breaker stall finalization: once capture
                    # has stopped, queued chunks must still be attempted so
                    # ``wait_for_done`` can never hang on the breaker.
                    and (self._stop_requested or self._breaker.allow_dispatch())
                ):
                    batch = self._take_batch_locked()
                    self._in_flight += 1
                    return batch
                # Blocked: keep the chunk queued and wait for capacity (or a
                # health-probe outcome). Probe only while capture is live.
                if not self._stop_requested:
                    probe = self._breaker.try_begin_probe()
                if not probe:
                    self._cv.wait(0.25)
                    continue
            # Breaker cooldown elapsed: probe /health outside the lock.
            try:
                healthy = bool(self._breaker_health())
            except Exception:
                healthy = False
            self._breaker.finish_probe(healthy)
            with self._cv:
                self._cv.notify_all()

    def _worker_loop(self, generation: int) -> None:
        try:
            while True:
                batch = self._acquire_batch(generation)
                if batch is None:
                    return
                seq, pcm, duration, chunk_count, language = batch
                # Transcribe OUTSIDE the lock, then release the in-flight slot in
                # a ``finally`` so NO exception type (including BaseException)
                # can leak the slot and hang ``_maybe_finish_locked`` forever.
                outcome: Optional[Tuple[str, Any]] = None
                try:
                    outcome = self._transcribe_batch(
                        generation, seq, pcm, duration, language
                    )
                except Exception as err:  # never let a worker die silently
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
                        # A newer session (or close) owns the state now; the old
                        # worker must not touch counters/events.
                        return
                    self._outcomes[seq] = (outcome, chunk_count)
                    self._drain_outcomes_locked()
                    self._maybe_finish_locked()
                    self._cv.notify_all()
        except BaseException:
            # The per-batch ``finally`` already released the in-flight slot, so
            # never decrement again here. Best-effort: let waiters finish if this
            # worker died unexpectedly, then re-raise.
            with self._cv:
                if generation == self._generation:
                    self._maybe_finish_locked()
                self._cv.notify_all()
            raise

    def _take_batch_locked(self) -> Tuple[int, bytes, float, int, str]:
        first_pcm, first_dur = self._pending.popleft()
        parts = [first_pcm]
        duration = first_dur
        chunk_count = 1
        worker_count = max(1, len(self._workers))
        # Merge backlog only when every worker is already busy (this worker
        # included); with a free worker available, spread chunks instead.
        if self._in_flight + 1 >= worker_count:
            # Hard-ceiling a coalesced batch at the Whisper window so an
            # over-large ``stream_batch_max_seconds`` can never ship audio the
            # backend would truncate. (Single chunks are ~2 s from the
            # segmenter, so they never approach this bound.)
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

    def _drain_outcomes_locked(self) -> None:
        while self._next_emit_seq in self._outcomes:
            (kind, payload), chunk_count = self._outcomes.pop(self._next_emit_seq)
            self._next_emit_seq += 1
            self._emitted_chunks += chunk_count
            if kind == "transcript":
                result: TranscriptResult = payload
                # Ordered emission is also the right place for stateful
                # duplicate-loop suppression across chunks (workers finish out
                # of order, so this must not run inside worker threads).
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
