"""Replay a recording through the same hub, plots and 3D view.

Accepted inputs (auto-detected):
  * this tool's CSV (host_time_iso,host_time_s,source,<fields>...,event,extra)
  * the iPhone app's Record CSV (time_s,timestamp,yaw,pitch,...,spm)
  * any CSV with a time column (host_time_s/time_s/t/time) and known field names
  * a raw text log (tools/record_raw.py output, `pio device monitor` capture,
    or this tool's *_raw.txt): r: lines are timed at 100 Hz, normal lines at 25 Hz
"""
from __future__ import annotations

import csv
import time
from dataclasses import dataclass
from pathlib import Path

from ..protocol import NORMAL_FIELDS, NORMAL_RATE_HZ, RAW_FIELDS, RAW_RATE_HZ, Sample, parse_line
from .base import Source

TIME_COLUMNS = ("host_time_s", "time_s", "t", "time")


@dataclass
class Item:
    t: float
    kind: str  # "sample" | "event" | "text"
    sample: Sample | None = None
    label: str = ""  # event label, or text line
    text_kind: str = ""


@dataclass
class Recording:
    path: Path
    fmt: str  # "host-csv" | "iphone-csv" | "csv" | "text"
    items: list[Item]

    @property
    def duration(self) -> float:
        return self.items[-1].t - self.items[0].t if self.items else 0.0

    @property
    def samples(self) -> list[Sample]:
        return [i.sample for i in self.items if i.sample is not None]


def _float(s: str | None) -> float | None:
    if s is None:
        return None
    s = s.strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _sample_from_row(row: dict[str, str], fields: tuple[str, ...], kind: str) -> Sample | None:
    values, tokens = {}, {}
    for f in fields:
        v = _float(row.get(f))
        if v is not None:
            values[f] = v
            tokens[f] = row[f].strip()
    if not values:
        return None
    for f in fields:
        values.setdefault(f, float("nan"))
    extra = {}
    for part in (row.get("extra") or "").split(";"):
        k, sep, v = part.partition("=")
        if sep:
            extra[k] = v
    return Sample(kind, values, tokens, extra)


def load_csv(path: Path, header: list[str]) -> Recording:
    if header[:2] == ["host_time_iso", "host_time_s"]:
        fmt = "host-csv"
    elif header[:2] == ["time_s", "timestamp"]:
        fmt = "iphone-csv"
    else:
        fmt = "csv"
    tcol = next((c for c in TIME_COLUMNS if c in header), None)
    items: list[Item] = []
    with open(path, newline="", encoding="utf-8", errors="replace") as f:
        for n, row in enumerate(csv.DictReader(f)):
            t = _float(row.get(tcol)) if tcol else None
            if t is None:
                t = n / NORMAL_RATE_HZ if not items else items[-1].t
            for fields, kind in ((NORMAL_FIELDS, "normal"), (RAW_FIELDS, "raw")):
                s = _sample_from_row(row, fields, kind)
                if s is not None:
                    s.t = t
                    items.append(Item(t, "sample", s))
                    break
            label = (row.get("event") or "").strip()
            if label:
                items.append(Item(t, "event", label=label))
    return Recording(path, fmt, items)


def load_text(path: Path) -> Recording:
    items: list[Item] = []
    n_raw = n_norm = 0
    t = 0.0
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            p = parse_line(line)
            if p.kind == "empty":
                continue
            if p.sample is not None:
                if p.kind == "raw":
                    t = n_raw / RAW_RATE_HZ
                    n_raw += 1
                else:
                    t = n_norm / NORMAL_RATE_HZ
                    n_norm += 1
                p.sample.t = t
                items.append(Item(t, "sample", p.sample, label=p.text))
            else:
                items.append(Item(t, "text", label=p.text, text_kind=p.kind))
    return Recording(path, "text", items)


def load_recording(path: str | Path) -> Recording:
    path = Path(path)
    with open(path, encoding="utf-8", errors="replace") as f:
        first = f.readline()
    header = next(csv.reader([first]), [])
    header = [h.strip().lstrip("﻿") for h in header]
    known = set(NORMAL_FIELDS) | set(RAW_FIELDS)
    if len(header) > 2 and known & set(header) and not first.lstrip().startswith(("r:", "yaw:")):
        rec = load_csv(path, header)
    else:
        rec = load_text(path)
    rec.items.sort(key=lambda i: i.t)  # stable: keeps file order at equal times
    return rec


class ReplaySource(Source):
    name = "replay"

    def __init__(self, hub, recording: Recording, speed: float = 1.0):
        super().__init__(hub, auto_reconnect=False)
        self.rec = recording
        self.speed = speed  # 0 = as fast as possible
        self.paused = False
        self.position = 0.0  # fraction played
        self.done = False

    def set_speed(self, speed: float) -> None:
        self.speed = speed

    def run(self) -> None:
        items = self.rec.items
        if not items:
            self.hub.set_status("replay: file has no data", connected=False)
            self.done = True
            return
        t_first = items[0].t
        self.hub.set_status(f"replay: {self.rec.path.name} ({self.rec.fmt}, {self.rec.duration:.0f} s)",
                            connected=True)
        file_t = 0.0  # file seconds played so far
        last_wall = time.monotonic()
        i = 0
        while i < len(items) and not self._stop.is_set():
            now = time.monotonic()
            if self.paused:
                last_wall = now
                self._stop.wait(0.05)
                continue
            if self.speed <= 0:
                file_t = float("inf")
                budget = 500  # chunk so the GUI keeps up
            else:
                file_t += (now - last_wall) * self.speed
                budget = 1_000_000
            last_wall = now
            while i < len(items) and items[i].t - t_first <= file_t and budget > 0:
                it = items[i]
                rel = it.t - t_first
                if it.kind == "sample":
                    it.sample.t = rel
                    self.hub.feed_sample(it.sample, self.name, console_text=it.label or None)
                elif it.kind == "event":
                    self.hub.add_replayed_event(rel, it.label)
                else:
                    self.hub.feed_text(it.text_kind, it.label)
                i += 1
                budget -= 1
            self.position = i / len(items)
            if self.speed <= 0:
                file_t = items[i - 1].t - t_first if i else 0.0
            self._stop.wait(0.003 if self.speed <= 0 else 0.01)
        self.done = i >= len(items)
        self.hub.set_status("replay: finished" if self.done else "replay: stopped", connected=False)
