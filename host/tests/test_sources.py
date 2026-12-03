import os
import sys
import time

import pytest

from dhoop_host.hub import DataHub
from dhoop_host.logger import CsvLogger
from dhoop_host.protocol import parse_line
from dhoop_host.sources.fake import BOOT_LINES, FakeBand, FakeSource
from dhoop_host.sources.replay import ReplaySource, load_recording

NORMAL = "yaw:12.3,pitch:-4.5,roll:1.2,bpm:72,pulse:31.4,ir_k:118.2,q:64,mot:0,steps:1234,act:2,spm:108"


def wait_for(cond, timeout=5.0):
    t0 = time.monotonic()
    while not cond():
        if time.monotonic() - t0 > timeout:
            return False
        time.sleep(0.01)
    return True


# ---------------- fake source ----------------
def test_fake_band_lines_parse_and_scenario_is_realistic():
    band = FakeBand(seed=1)
    kinds, samples = {}, []
    for _ in range(int(120 * 25)):  # one full scenario
        for line in band.step():
            p = parse_line(line)
            kinds[p.kind] = kinds.get(p.kind, 0) + 1
            if p.sample:
                samples.append(p.sample)
    assert kinds["normal"] == 3000
    assert kinds.get("log", 0) >= 3 and kinds.get("malformed", 0) >= 1
    bpms = [s.values["bpm"] for s in samples if s.values["bpm"] > 0]
    assert len(bpms) > 1000 and 55 < min(bpms) and max(bpms) < 140
    assert max(abs(s.values["pulse"]) for s in samples) < 120
    assert samples[-1].values["steps"] > 80  # walked and ran
    assert {int(s.values["act"]) for s in samples} == {0, 1, 2, 3}
    assert any(s.values["ir_k"] < 20 for s in samples) and any(s.values["ir_k"] > 100 for s in samples)


def test_fake_band_is_deterministic_and_raw_mode():
    a, b = FakeBand(seed=5), FakeBand(seed=5)
    assert [a.step() for _ in range(50)] == [b.step() for _ in range(50)]
    raw = FakeBand(raw=True, glitches=False)
    lines = [ln for _ in range(200) for ln in raw.step()]
    assert all(parse_line(ln).kind == "raw" for ln in lines)


def test_fake_source_streams_at_25hz_with_boot_text():
    hub = DataHub()
    src = FakeSource(hub)
    src.start()
    time.sleep(1.0)
    src.stop()
    assert not src.running
    assert 20 <= hub.data_lines <= 30
    assert hub.log_lines >= 6 and hub.text_lines >= len(BOOT_LINES) - 6
    src.zero_yaw()
    assert src.band.yaw_offset == src.band.yaw


# ---------------- replay ----------------
IPHONE_CSV = """time_s,timestamp,yaw,pitch,roll,bpm,pulse,ir_k,q,mot,steps,act,spm
0.012,2026-12-01T19:30:05.123Z,12.3,-4.5,1.2,72.0,31.4,118.2,64,0,1234,2,108
0.052,2026-12-01T19:30:05.163Z,12.4,-4.4,1.1,72.0,20.1,118.0,64,0,1235,2,108
0.092,2026-12-01T19:30:05.203Z,12.5,-4.3,1.0,72.0,-3.0,117.9,65,0,1235,2,108
"""

RAW_TXT = """ESP-ROM:esp32s3-20210327
I (300) main: Calibrating gyro, keep the IMU still...
r:118234,0,36,0.012,-0.034,0.998,0
r:118240,0,36,0.013,-0.033,0.997,0
r:1182
r:118251,1,36,0.020,-0.030,0.990,0
"""


def test_replay_iphone_csv(tmp_path):
    p = tmp_path / "2026-12-01_19-30-05.csv"
    p.write_text(IPHONE_CSV)
    rec = load_recording(p)
    assert rec.fmt == "iphone-csv"
    assert [s.values["steps"] for s in rec.samples] == [1234, 1235, 1235]
    assert rec.samples[0].t == pytest.approx(0.012)
    assert rec.duration == pytest.approx(0.08)


def test_replay_raw_text_log(tmp_path):
    p = tmp_path / "wrist.txt"
    p.write_text(RAW_TXT)
    rec = load_recording(p)
    assert rec.fmt == "text"
    assert len(rec.samples) == 3 and all(s.kind == "raw" for s in rec.samples)
    assert [s.t for s in rec.samples] == pytest.approx([0.0, 0.01, 0.02])
    kinds = [i.text_kind for i in rec.items if i.kind == "text"]
    assert kinds == ["text", "log", "malformed"]


def test_replay_own_csv_roundtrip_with_events_and_mixed_modes(tmp_path):
    lg = CsvLogger(tmp_path, name="own.csv")
    lg.write_sample(parse_line(NORMAL).sample, "serial")
    lg.write_event("finger on")
    lg.write_sample(parse_line(NORMAL.replace("bpm:72", "bpm:75")).sample, "serial")
    lg.write_sample(parse_line("r:118234,0,36,0.012,-0.034,0.998,0").sample, "serial")
    lg.close()
    rec = load_recording(lg.path)
    assert rec.fmt == "host-csv"
    assert [s.kind for s in rec.samples] == ["normal", "normal", "raw"]
    assert rec.samples[1].values["bpm"] == 75
    assert [i.label for i in rec.items if i.kind == "event"] == ["finger on"]


def test_replay_source_plays_everything_at_max_speed(tmp_path):
    p = tmp_path / "w.txt"
    p.write_text(RAW_TXT)
    hub = DataHub()
    hub.reset_session(replay=True)
    src = ReplaySource(hub, load_recording(p), speed=0)
    src.start()
    assert wait_for(lambda: src.done)
    src.stop()
    assert hub.data_lines == 3 and hub.malformed == 1 and hub.log_lines == 1
    assert hub.clock() == pytest.approx(0.02)
    assert src.position == 1.0


def test_replay_source_real_time_speed_and_events(tmp_path):
    lines = ["time_s,timestamp,yaw,pitch,roll,bpm,pulse,ir_k,q,mot,steps,act,spm,event"]
    for i in range(26):  # 1.0 s of data
        ev = "go" if i == 10 else ""
        lines.append(f"{i * 0.04:.2f},x,{i},0,0,70,0,120,80,0,0,0,0,{ev}")
    p = tmp_path / "e.csv"
    p.write_text("\n".join(lines) + "\n")
    hub = DataHub()
    hub.reset_session(replay=True)
    src = ReplaySource(hub, load_recording(p), speed=4.0)
    t0 = time.monotonic()
    src.start()
    assert wait_for(lambda: src.done)
    elapsed = time.monotonic() - t0
    assert 0.15 < elapsed < 0.8  # 1 s of data at 4x
    d = hub.drain()
    assert len(d.samples) == 26 and [e.label for e in d.events] == ["go"]
    assert d.events[0].t == pytest.approx(0.4)


# ---------------- serial (real reader thread on a pseudo-terminal) ----------------
@pytest.mark.skipif(sys.platform == "win32", reason="pty is POSIX only")
def test_serial_source_reads_lines_from_a_pty(tmp_path):
    from dhoop_host.sources.serial_src import SerialSource

    master, slave = os.openpty()
    port = os.ttyname(slave)
    hub = DataHub()
    lg = CsvLogger(tmp_path, name="s.csv")
    hub.start_logging(lg)
    src = SerialSource(hub, port=port, auto_reconnect=False)
    src.start()
    assert wait_for(lambda: hub.connected)
    os.write(master, b"I (5) main: boot\r\n" + (NORMAL + "\r\n").encode() * 3 + NORMAL[:20].encode())
    os.write(master, NORMAL[20:].encode() + b"\r\n")
    assert wait_for(lambda: hub.data_lines == 4)
    src.stop()
    assert not src.running
    hub.stop_logging()
    os.close(master)
    os.close(slave)
    assert hub.log_lines == 1 and hub.malformed == 0
    assert lg.rows == 4
    assert hub.status_text == "serial: disconnected"


def test_auto_port_prefers_espressif(monkeypatch):
    from dhoop_host.sources import serial_src

    class P:
        def __init__(self, device, vid, desc=""):
            self.device, self.vid, self.description = device, vid, desc

    fake = [P("/dev/cu.Bluetooth-Incoming-Port", None), P("/dev/tty.usbmodem2101", 0x303A),
            P("/dev/cu.usbserial-1", 0x10C4), P("/dev/cu.usbmodem2101", 0x303A, "USB JTAG/serial debug unit")]
    import serial.tools.list_ports as lp

    monkeypatch.setattr(lp, "comports", lambda: fake)
    assert serial_src.auto_port() == "/dev/cu.usbmodem2101"
    assert serial_src.list_ports()[0].device == "/dev/cu.usbmodem2101"
    monkeypatch.setattr(lp, "comports", lambda: [P("COM7", 0x303A, "USB Serial Device")])
    assert serial_src.auto_port() == "COM7"
    monkeypatch.setattr(lp, "comports", lambda: [P("COM3", 0x1234)])
    assert serial_src.auto_port() is None
