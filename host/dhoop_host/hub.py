"""DataHub: the thread-safe meeting point between data sources, the CSV logger,
the session stats and the GUI.

Sources (serial thread, BLE asyncio thread, fake/replay threads) call
feed_line()/feed_sample(). Parsing and logging happen right there, off the GUI
thread. The GUI calls drain() on a ~30 fps timer to collect new samples.
"""
from __future__ import annotations

import collections
import threading
import time
from dataclasses import dataclass

from .logger import CsvLogger
from .protocol import NORMAL_RATE_HZ, RAW_RATE_HZ, Sample, parse_line
from .stats import SessionStats


@dataclass
class Event:
    t: float
    label: str


@dataclass
class Drained:
    samples: list[Sample]
    events: list[Event]
    console: list[tuple[str, str]]  # (kind, text)
    generation: int  # changes when the session is reset (GUI clears buffers)


class DataHub:
    def __init__(self, console_max: int = 5000):
        self._lock = threading.RLock()
        self.logger: CsvLogger | None = None
        self.replay_mode = False
        self._console_max = console_max
        self.status_text = "Not connected"
        self.connected = False
        self.source_name = ""
        self.hrs_bpm: int | None = None
        self.generation = 0
        self.reset_session()

    # ----- session -----
    def reset_session(self, replay: bool | None = None) -> None:
        with self._lock:
            if replay is not None:
                self.replay_mode = replay
            self.t0 = time.monotonic()
            self.stats = SessionStats()
            self.lines_total = 0
            self.data_lines = 0
            self.log_lines = 0
            self.text_lines = 0
            self.malformed = 0
            self._lost_done = 0  # lost-line estimate of finished connection segments
            self.mode: str | None = None
            self.last_line_mono: float | None = None
            self.last_sample: Sample | None = None
            self._segments: dict[str, list[float]] = {}  # kind -> [first_t, last_t, count]
            self._arrivals: collections.deque[float] = collections.deque()
            self._pending: list[Sample] = []
            self._events: list[Event] = []
            self._console: collections.deque[tuple[str, str]] = collections.deque(maxlen=self._console_max)
            self.generation += 1

    def connection_started(self) -> None:
        """A (re)connect: don't count the gap before it as lost lines."""
        with self._lock:
            self._lost_done += self._segment_lost()
            self._segments.clear()

    def clock(self) -> float:
        """Current time on the session clock (plot x axis)."""
        with self._lock:
            if self.replay_mode:
                return self.last_sample.t if self.last_sample else 0.0
            return time.monotonic() - self.t0

    # ----- status from sources -----
    def set_status(self, text: str, connected: bool | None = None) -> None:
        with self._lock:
            self.status_text = text
            if connected is not None:
                self.connected = connected

    def console(self, text: str, kind: str = "host") -> None:
        with self._lock:
            self._console.append((kind, text))

    # ----- data in -----
    def feed_line(self, line: str, source: str) -> str:
        """One text line from a live source. Returns the parsed kind."""
        now = time.monotonic()
        parsed = parse_line(line)
        if parsed.kind == "empty":
            return parsed.kind
        with self._lock:
            self.lines_total += 1
            self.last_line_mono = now
            if self.logger:
                self.logger.write_raw_line(parsed.text)
            if parsed.sample is not None:
                parsed.sample.t = now - self.t0
                self._accept(parsed.sample, source, now)
            elif parsed.kind == "log":
                self.log_lines += 1
            elif parsed.kind == "text":
                self.text_lines += 1
            else:
                self.malformed += 1
            self._console.append((parsed.kind, parsed.text))
        return parsed.kind

    def feed_sample(self, sample: Sample, source: str, console_text: str | None = None) -> None:
        """An already-parsed sample (replay). sample.t must be set."""
        now = time.monotonic()
        with self._lock:
            self.lines_total += 1
            self.last_line_mono = now
            self._accept(sample, source, now)
            if console_text:
                self._console.append((sample.kind, console_text))

    def feed_text(self, kind: str, text: str) -> None:
        """A non-data line from replay (kept for the console only)."""
        with self._lock:
            self.lines_total += 1
            if kind == "log":
                self.log_lines += 1
            elif kind == "malformed":
                self.malformed += 1
            else:
                self.text_lines += 1
            self._console.append((kind, text))

    def _accept(self, s: Sample, source: str, now: float) -> None:
        self.data_lines += 1
        self.mode = s.kind
        seg = self._segments.get(s.kind)
        if seg is None:
            self._segments[s.kind] = [s.t, s.t, 1]
        else:
            seg[1] = s.t
            seg[2] += 1
        self._arrivals.append(now)
        self.stats.add(s)
        if self.logger:
            self.logger.write_sample(s, source, mono=now)
        self.last_sample = s
        self._pending.append(s)

    def _segment_lost(self) -> int:
        """Lines the board sent but we didn't get, from the time span vs. the count
        (robust to bursty USB/BLE delivery; one line of timing jitter is tolerated)."""
        lost = 0
        for kind, (first, last, count) in self._segments.items():
            rate = RAW_RATE_HZ if kind == "raw" else NORMAL_RATE_HZ
            expected = round((last - first) * rate) + 1
            lost += max(0, expected - int(count) - 1)
        return lost

    @property
    def gaps_lost(self) -> int:
        with self._lock:
            return self._lost_done + self._segment_lost()

    # ----- events -----
    def mark_event(self, label: str, source: str = "host") -> Event:
        with self._lock:
            ev = Event(self.clock(), label)
            self._events.append(ev)
            if self.logger:
                self.logger.write_event(label, source=source)
            self._note_label(label)
            self._console.append(("event", f"EVENT @ {ev.t:.2f}s: {label}"))
            return ev

    def _note_label(self, label: str) -> None:
        if label.startswith("watch_bpm="):
            try:
                self.stats.note_watch_bpm(float(label.split("=", 1)[1]))
            except ValueError:
                pass

    def add_replayed_event(self, t: float, label: str) -> None:
        with self._lock:
            self._events.append(Event(t, label))
            self._note_label(label)
            if self.logger:
                self.logger.write_event(label, source="replay")
            self._console.append(("event", f"EVENT @ {t:.2f}s: {label}"))

    # ----- logging -----
    def start_logging(self, logger: CsvLogger) -> None:
        with self._lock:
            if self.logger:
                self.logger.close()
            self.logger = logger

    def stop_logging(self) -> CsvLogger | None:
        with self._lock:
            logger, self.logger = self.logger, None
        if logger:
            logger.close()
        return logger

    # ----- data out -----
    def drain(self) -> Drained:
        with self._lock:
            out = Drained(self._pending, self._events, list(self._console), self.generation)
            self._pending, self._events = [], []
            self._console.clear()
            return out

    def line_rate(self, window: float = 2.0) -> float:
        now = time.monotonic()
        with self._lock:
            while self._arrivals and now - self._arrivals[0] > window:
                self._arrivals.popleft()
            return len(self._arrivals) / window

    def last_line_age(self) -> float | None:
        with self._lock:
            return None if self.last_line_mono is None else time.monotonic() - self.last_line_mono
