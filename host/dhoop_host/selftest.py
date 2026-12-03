"""Headless checks (no display, no Qt):

  --selftest            fake source -> hub -> CSV logger -> verify file -> replay it
  --serial-test SECONDS the real board over USB: wait for data after the reset,
                        record SECONDS of it to CSV, verify columns and rates
"""
from __future__ import annotations

import csv
import datetime as dt
import math
import tempfile
import time
from pathlib import Path

from .hub import DataHub
from .logger import COLUMNS, CsvLogger
from .protocol import NORMAL_FIELDS, RAW_FIELDS
from .sources.fake import FakeSource
from .sources.replay import load_recording


class Checker:
    def __init__(self):
        self.failures = 0

    def check(self, ok: bool, what: str) -> bool:
        print(f"  [{'PASS' if ok else 'FAIL'}] {what}")
        if not ok:
            self.failures += 1
        return ok


def _read_csv(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.reader(f)
        header = next(reader)
        rows = [dict(zip(header, r)) for r in reader]
    return header, rows


def verify_csv(c: Checker, path: Path, fields: tuple[str, ...], source: str,
               expect_rows: float | None, events: int | None) -> list[dict[str, str]]:
    header, rows = _read_csv(path)
    c.check(tuple(header) == COLUMNS, f"header is the fixed {len(COLUMNS)} columns")
    data = [r for r in rows if not r["event"]]
    evs = [r for r in rows if r["event"]]
    if expect_rows is not None:
        c.check(abs(len(data) - expect_rows) <= max(3, 0.15 * expect_rows),
                f"{len(data)} data rows (expected ~{expect_rows:.0f})")
    if events is not None:
        c.check(len(evs) == events, f"{len(evs)} event row(s) (expected {events})")
    ok_fields = all(all(not math.isnan(float(r[f])) for f in fields) for r in data)
    c.check(ok_fields, f"every data row has all {len(fields)} fields: {','.join(fields)}")
    c.check(all(r["source"] == source for r in data), f"source column = {source}")
    ts = [float(r["host_time_s"]) for r in rows]
    c.check(all(b >= a for a, b in zip(ts, ts[1:])), "host_time_s never goes backwards")
    try:
        for r in rows:
            assert r["host_time_iso"].endswith("Z")
            dt.datetime.fromisoformat(r["host_time_iso"].replace("Z", "+00:00"))
        iso_ok = True
    except (AssertionError, ValueError):
        iso_ok = False
    c.check(iso_ok, "host_time_iso is UTC ISO-8601 with ms")
    return data


def run_selftest(seconds: float = 3.0, keep: str | None = None) -> int:
    c = Checker()
    folder = Path(keep) if keep else Path(tempfile.mkdtemp(prefix="dhoop_selftest_"))
    print(f"Self-test: fake band -> logger for {seconds:.0f} s, files in {folder}")

    hub = DataHub()
    logger = CsvLogger(folder, name="selftest_normal.csv", raw_text=True)
    hub.start_logging(logger)
    src = FakeSource(hub, raw=False, seed=7)
    t_start = time.monotonic()
    src.start()
    time.sleep(seconds / 2)
    hub.mark_event("selftest marker")
    _, mid_rows = _read_csv(logger.path)  # read while still open: proves rows are flushed
    c.check(len(mid_rows) > 5, f"{len(mid_rows)} rows already on disk while logging (flushed)")
    time.sleep(seconds - (time.monotonic() - t_start))
    src.stop()
    hub.stop_logging()
    elapsed = time.monotonic() - t_start
    c.check(hub.log_lines >= 6, f"{hub.log_lines} ESP-IDF log lines recognised, not logged as data")
    c.check(hub.text_lines >= 3, f"{hub.text_lines} boot-ROM text line(s) recognised as text")
    data = verify_csv(c, logger.path, NORMAL_FIELDS, "fake", 25 * elapsed, 1)
    c.check(hub.stats.normal_samples == len(data), "session stats saw every data row")
    raw_txt = logger.raw_path.read_text(encoding="utf-8")
    c.check("ESP-ROM:esp32s3" in raw_txt and "yaw:" in raw_txt, "raw text log has boot text and data lines")

    print("Self-test: raw-mode fake band for 1.5 s")
    hub2 = DataHub()
    logger2 = CsvLogger(folder, name="selftest_raw.csv", raw_text=True)
    hub2.start_logging(logger2)
    src2 = FakeSource(hub2, raw=True, seed=3, boot=False)
    t2 = time.monotonic()
    src2.start()
    time.sleep(1.5)
    src2.stop()
    hub2.stop_logging()
    verify_csv(c, logger2.path, RAW_FIELDS, "fake-raw", 100 * (time.monotonic() - t2), 0)

    print("Self-test: replay of the files just written")
    rec = load_recording(logger.path)
    c.check(rec.fmt == "host-csv", f"detected format {rec.fmt}")
    c.check(len(rec.samples) == len(data), f"replay has {len(rec.samples)} samples")
    c.check(sum(1 for i in rec.items if i.kind == "event") == 1, "replay has the marker event")
    rec2 = load_recording(logger2.raw_path)
    c.check(rec2.fmt == "text" and rec2.samples and rec2.samples[0].kind == "raw",
            f"raw text log replays as {len(rec2.samples)} raw samples")

    print(f"Self-test {'PASSED' if c.failures == 0 else f'FAILED ({c.failures} failure(s))'}")
    return 0 if c.failures == 0 else 1


def run_serial_test(seconds: float = 10.0, port: str | None = None, out_dir: str | None = None,
                    first_data_timeout: float = 20.0) -> int:
    from .sources.serial_src import SerialSource, auto_port, list_ports

    c = Checker()
    port = port or auto_port()
    print("Serial ports:", ", ".join(p.label for p in list_ports()) or "none")
    if not port:
        print("No Espressif / usbmodem port found. Is the board plugged in?")
        return 2
    folder = Path(out_dir) if out_dir else Path(tempfile.mkdtemp(prefix="dhoop_serialtest_"))
    hub = DataHub()
    logger = CsvLogger(folder, name="serialtest.csv", raw_text=True)
    hub.start_logging(logger)
    src = SerialSource(hub, port=port, auto_reconnect=False)
    print(f"Opening {port} (the board resets; waiting for data)...")
    t_open = time.monotonic()
    src.start()
    try:
        while hub.data_lines == 0 and time.monotonic() - t_open < first_data_timeout and src.running:
            time.sleep(0.05)
        t_first = time.monotonic() - t_open
        if not c.check(hub.data_lines > 0, f"first data line {t_first:.1f} s after opening"):
            print("  status:", hub.status_text)
            return 1
        n0, t0 = hub.data_lines, time.monotonic()
        time.sleep(seconds)
        n1, t1 = hub.data_lines, time.monotonic()
    finally:
        src.stop()
        hub.stop_logging()
    c.check(not src.running, "serial port closed, reader thread stopped")
    rate = (n1 - n0) / (t1 - t0)
    mode = hub.mode
    expect = 25.0 if mode == "normal" else 100.0
    c.check(abs(rate - expect) < 0.1 * expect, f"{rate:.2f} data lines/s over {t1 - t0:.1f} s ({mode} mode, expect {expect:.0f})")
    print(f"  lines total {hub.lines_total}, data {hub.data_lines}, ESP-IDF log {hub.log_lines}, "
          f"other text {hub.text_lines}, malformed {hub.malformed}, est. lost (gaps) {hub.gaps_lost}")
    fields = NORMAL_FIELDS if mode == "normal" else RAW_FIELDS
    data = verify_csv(c, logger.path, fields, "serial", None, 0)
    c.check(len(data) == hub.data_lines, f"{len(data)} CSV data rows = data lines received")
    if data:
        last = data[-1]
        print("  last row:", ", ".join(f"{f}={last[f]}" for f in fields))
        st = hub.stats
        print(f"  on skin {100 * (st.skin_fraction or 0):.0f}%, valid BPM {100 * (st.valid_fraction or 0):.0f}%, "
              f"steps {st.session_steps}")
    print(f"  CSV: {logger.path}")
    print(f"Serial test {'PASSED' if c.failures == 0 else f'FAILED ({c.failures} failure(s))'}")
    return 0 if c.failures == 0 else 1
