"""Growable time-series buffer with a cap, for the plots (numpy, no Qt)."""
from __future__ import annotations

import numpy as np

from .protocol import Sample


class SeriesBuffer:
    def __init__(self, fields: tuple[str, ...], capacity: int):
        self.fields = fields
        self.capacity = capacity
        self._t = np.empty(capacity * 2)
        self._v = np.empty((capacity * 2, len(fields)))
        self.n = 0

    def clear(self) -> None:
        self.n = 0

    def extend(self, samples: list[Sample]) -> None:
        if not samples:
            return
        if len(samples) > self.capacity:
            samples = samples[-self.capacity:]
        k = len(samples)
        if self.n + k > len(self._t):  # keep the newest `capacity` rows, contiguous
            keep = self.capacity - k
            self._t[:keep] = self._t[self.n - keep:self.n]
            self._v[:keep] = self._v[self.n - keep:self.n]
            self.n = keep
        rows = np.array([[s.values.get(f, np.nan) for f in self.fields] for s in samples], dtype=float)
        self._t[self.n:self.n + k] = [s.t for s in samples]
        self._v[self.n:self.n + k] = rows
        self.n += k

    @property
    def t(self) -> np.ndarray:
        return self._t[:self.n]

    def column(self, name: str) -> np.ndarray:
        return self._v[:self.n, self.fields.index(name)]

    def window(self, t_from: float) -> tuple[int, int]:
        """Index range of samples with t >= t_from (t is non-decreasing)."""
        start = int(np.searchsorted(self.t, t_from, side="left"))
        return max(0, start - 1), self.n

    @property
    def last_t(self) -> float | None:
        return float(self._t[self.n - 1]) if self.n else None
