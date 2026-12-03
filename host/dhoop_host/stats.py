"""Session statistics (pure Python, no Qt)."""
from __future__ import annotations

from dataclasses import dataclass, field

from .protocol import QUALITY_MIN, SKIN_IR_K, Sample


@dataclass
class SessionStats:
    normal_samples: int = 0
    raw_samples: int = 0
    valid_bpm_samples: int = 0  # bpm > 0
    good_bpm_samples: int = 0  # bpm > 0 and q >= QUALITY_MIN
    bpm_sum: float = 0.0
    bpm_min: float | None = None
    bpm_max: float | None = None
    skin_samples: int = 0
    session_steps: int = 0
    cadence_sum: float = 0.0
    cadence_samples: int = 0
    activity_samples: dict[int, int] = field(default_factory=lambda: {0: 0, 1: 0, 2: 0, 3: 0})
    first_t: float | None = None
    last_t: float | None = None
    _last_steps: int | None = None
    last_watch_bpm: float | None = None
    last_watch_band_bpm: float | None = None
    last_bpm: float = 0.0

    def add(self, s: Sample) -> None:
        if self.first_t is None:
            self.first_t = s.t
        self.last_t = s.t
        if s.kind == "raw":
            self.raw_samples += 1
            return
        self.normal_samples += 1
        bpm, q = s.get("bpm", 0.0), s.get("q", 0.0)
        self.last_bpm = bpm
        if bpm > 0:
            self.valid_bpm_samples += 1
            if q >= QUALITY_MIN:
                self.good_bpm_samples += 1
                self.bpm_sum += bpm
                self.bpm_min = bpm if self.bpm_min is None else min(self.bpm_min, bpm)
                self.bpm_max = bpm if self.bpm_max is None else max(self.bpm_max, bpm)
        if s.get("ir_k", 0.0) > SKIN_IR_K:
            self.skin_samples += 1
        steps = int(s.get("steps", 0))
        if self._last_steps is not None:
            # The board's count restarts at 0 when it resets; keep a session total.
            self.session_steps += steps - self._last_steps if steps >= self._last_steps else steps
        self._last_steps = steps
        act = int(s.get("act", 0))
        if act in self.activity_samples:
            self.activity_samples[act] += 1
        spm = s.get("spm", 0.0)
        if act in (2, 3) and spm > 0:
            self.cadence_sum += spm
            self.cadence_samples += 1

    def note_watch_bpm(self, watch_bpm: float) -> None:
        self.last_watch_bpm = watch_bpm
        self.last_watch_band_bpm = self.last_bpm

    @property
    def bpm_avg(self) -> float | None:
        return self.bpm_sum / self.good_bpm_samples if self.good_bpm_samples else None

    @property
    def valid_fraction(self) -> float | None:
        return self.valid_bpm_samples / self.normal_samples if self.normal_samples else None

    @property
    def skin_fraction(self) -> float | None:
        return self.skin_samples / self.normal_samples if self.normal_samples else None

    @property
    def cadence_avg(self) -> float | None:
        return self.cadence_sum / self.cadence_samples if self.cadence_samples else None

    @property
    def duration(self) -> float:
        if self.first_t is None or self.last_t is None:
            return 0.0
        return self.last_t - self.first_t
