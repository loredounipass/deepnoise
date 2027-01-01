"""Thread-safe PCM sample FIFO used to buffer device callback blocks.

A hard sample cap protects against unbounded drift; reads zero-pad when
starved so the mixer never fabricates or drops timing.
"""
from __future__ import annotations

import collections
import threading
from typing import List, Optional

import numpy as np

from .constants import _FIFO_MAX


class _PcmFifo:
    """Thread-safe FIFO of float32 mono blocks with a hard sample cap."""

    def __init__(self, max_samples: int = _FIFO_MAX):
        self._dq: collections.deque[np.ndarray] = collections.deque()
        self._n = 0
        self._lock = threading.Lock()
        self._max = int(max_samples)

    def push(self, arr: np.ndarray) -> None:
        if arr.size == 0:
            return
        with self._lock:
            self._dq.append(arr)
            self._n += int(arr.size)
            while self._n > self._max and self._dq:
                old = self._dq.popleft()
                self._n -= int(old.size)

    def read(self, n: int) -> np.ndarray:
        """Pops up to ``n`` samples, zero-padding when starved; returns exactly n."""
        out: List[np.ndarray] = []
        got = 0
        leftover: Optional[np.ndarray] = None
        with self._lock:
            while got < n and self._dq:
                blk = self._dq.popleft()
                self._n -= int(blk.size)
                if got + blk.size <= n:
                    out.append(blk)
                    got += int(blk.size)
                else:
                    need = n - got
                    out.append(blk[:need])
                    leftover = blk[need:]
                    got = n
                    break
            if leftover is not None and leftover.size:
                self._dq.appendleft(leftover)
                self._n += int(leftover.size)
        if got == n:
            if len(out) == 1:
                return out[0].astype(np.float32, copy=False)
            return np.concatenate(out).astype(np.float32, copy=False)
        arr = (
            np.concatenate(out)
            if out
            else np.zeros(0, dtype=np.float32)
        )
        return np.concatenate([arr, np.zeros(n - arr.size, dtype=np.float32)])

    @property
    def available(self) -> int:
        with self._lock:
            return self._n

    def clear(self) -> None:
        with self._lock:
            self._dq.clear()
            self._n = 0

    def trim_keep_newest(self, n: int) -> None:
        """Drops the oldest samples, keeping at most the newest ``n``."""
        keep = max(0, int(n))
        with self._lock:
            if self._n <= keep:
                return
            drop = self._n - keep
            while drop > 0 and self._dq:
                blk = self._dq[0]
                if blk.size <= drop:
                    self._dq.popleft()
                    self._n -= int(blk.size)
                    drop -= int(blk.size)
                else:
                    self._dq[0] = blk[drop:]
                    self._n -= int(drop)
                    drop = 0
