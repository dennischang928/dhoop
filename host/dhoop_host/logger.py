"""CSV logger. Every row is flushed to the OS at once and fsync'd about once a
second, so a crash of this program loses nothing and a power cut at most ~1 s.

Columns (fixed, one file can hold both firmware modes):
    host_time_iso, host_time_s, source, <normal fields>, <raw fields>, event, extra
"""
from __future__ import annotations

import csv
import datetime as dt
import os
import threading
import time
from pathlib import Path

from .protocol import NORMAL_FIELDS, RAW_FIELDS, Sample, format_value

COLUMNS = ("host_time_iso", "host_time_s", "source", *NORMAL_FIELDS, *RAW_FIELDS, "event", "extra")


def default_log_dir() -> Path:
    """host/logs/ when run from the source tree, else ~/DhoopHost/logs/."""
    host = Path(__file__).resolve().parents[1]
    if (host / "pyproject.toml").exists():
        return host / "logs"
    return Path.home() / "DhoopHost" / "logs"


def utc_iso(ts: float | None = None) -> str:
    when = dt.datetime.fromtimestamp(time.time() if ts is None else ts, tz=dt.timezone.utc)
    return when.isoformat(timespec="milliseconds").replace("+00:00", "Z")


def timestamped_name(prefix: str = "dhoop", suffix: str = ".csv") -> str:
    return f"{prefix}_{dt.datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}{suffix}"


class CsvLogger:
    def __init__(self, folder: str | os.PathLike, name: str | None = None,
                 raw_text: bool = False, fsync_interval: float = 1.0):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / (name or timestamped_name())
        self.raw_path = self.path.with_name(self.path.stem + "_raw.txt") if raw_text else None
        self._lock = threading.Lock()
        self._fsync_interval = fsync_interval
        self._file = open(self.path, "w", newline="", encoding="utf-8")
        self._writer = csv.writer(self._file)
        self._writer.writerow(COLUMNS)
        self._raw = open(self.raw_path, "w", encoding="utf-8") if self.raw_path else None
        self._t0 = time.monotonic()
        self._last_sync = self._t0
        self.rows = 0
        self.events = 0
        self._flush(force_sync=True)

    @property
    def closed(self) -> bool:
        return self._file is None

    def _row(self, source: str, mono: float | None, wall: float | None) -> list[str]:
        mono = time.monotonic() if mono is None else mono
        return [utc_iso(wall), f"{mono - self._t0:.3f}", source]

    def write_sample(self, sample: Sample, source: str, mono: float | None = None,
                     wall: float | None = None, event: str = "") -> None:
        row = self._row(source, mono, wall)
        fields = NORMAL_FIELDS if sample.kind == "normal" else RAW_FIELDS
        cells = {f: sample.tokens.get(f) or format_value(sample.get(f)) for f in fields}
        row += [cells.get(f, "") for f in NORMAL_FIELDS]
        row += [cells.get(f, "") for f in RAW_FIELDS]
        row += [event, ";".join(f"{k}={v}" for k, v in sample.extra.items())]
        self._write(row)
        self.rows += 1

    def write_event(self, label: str, source: str = "host", mono: float | None = None,
                    wall: float | None = None) -> None:
        row = self._row(source, mono, wall)
        row += [""] * (len(NORMAL_FIELDS) + len(RAW_FIELDS)) + [label, ""]
        self._write(row, force_sync=True)
        self.events += 1

    def write_raw_line(self, line: str) -> None:
        if self._raw is None:
            return
        with self._lock:
            if self._raw is not None:
                self._raw.write(line.rstrip("\r\n") + "\n")
                self._raw.flush()

    def _write(self, row: list[str], force_sync: bool = False) -> None:
        with self._lock:
            if self._file is None:
                return
            self._writer.writerow(row)
            self._flush(force_sync)

    def _flush(self, force_sync: bool = False) -> None:
        self._file.flush()
        if self._raw:
            self._raw.flush()
        now = time.monotonic()
        if force_sync or now - self._last_sync >= self._fsync_interval:
            os.fsync(self._file.fileno())
            if self._raw:
                os.fsync(self._raw.fileno())
            self._last_sync = now

    def close(self) -> None:
        with self._lock:
            if self._file is None:
                return
            self._flush(force_sync=True)
            self._file.close()
            self._file = None
            if self._raw:
                self._raw.close()
                self._raw = None
