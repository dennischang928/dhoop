import csv
import datetime as dt
import time

from dhoop_host.buffers import SeriesBuffer
from dhoop_host.hub import DataHub
from dhoop_host.logger import COLUMNS, CsvLogger
from dhoop_host.protocol import NORMAL_FIELDS, RAW_FIELDS, Sample, parse_line
from dhoop_host.stats import SessionStats

NORMAL = "yaw:12.3,pitch:-4.5,roll:1.2,bpm:72,pulse:31.4,ir_k:118.2,q:64,mot:0,steps:1234,act:2,spm:108"


def rows(path):
    with open(path, newline="") as f:
        return list(csv.reader(f))


def test_columns_are_named_and_complete():
    assert COLUMNS[:3] == ("host_time_iso", "host_time_s", "source")
    assert COLUMNS[3:3 + len(NORMAL_FIELDS)] == NORMAL_FIELDS
    assert COLUMNS[3 + len(NORMAL_FIELDS):3 + len(NORMAL_FIELDS) + len(RAW_FIELDS)] == RAW_FIELDS
    assert COLUMNS[-2:] == ("event", "extra")


def test_logger_writes_and_flushes_before_close(tmp_path):
    lg = CsvLogger(tmp_path, name="t.csv")
    lg.write_sample(parse_line(NORMAL).sample, "serial")
    lg.write_sample(parse_line("r:118234,0,36,0.012,-0.034,0.998,0").sample, "BLE")
    lg.write_event("start walking")
    r = rows(lg.path)  # file still open: must already be on disk
    assert tuple(r[0]) == COLUMNS
    assert len(r) == 4
    d = dict(zip(r[0], r[1]))
    assert d["source"] == "serial" and d["yaw"] == "12.3" and d["bpm"] == "72" and d["ir"] == ""
    assert d["event"] == ""
    dt.datetime.fromisoformat(d["host_time_iso"].replace("Z", "+00:00"))
    assert d["host_time_iso"].endswith("Z") and len(d["host_time_iso"].split(".")[1]) == 4  # ms + Z
    raw = dict(zip(r[0], r[2]))
    assert raw["ir"] == "118234" and raw["az"] == "0.998" and raw["yaw"] == "" and raw["source"] == "BLE"
    ev = dict(zip(r[0], r[3]))
    assert ev["event"] == "start walking" and ev["yaw"] == ""
    lg.close()
    assert lg.closed
    lg.write_event("after close is ignored")
    assert len(rows(lg.path)) == 4


def test_logger_extra_and_raw_text(tmp_path):
    lg = CsvLogger(tmp_path, raw_text=True)
    lg.write_sample(parse_line(NORMAL + ",temp:31.5").sample, "serial")
    lg.write_raw_line("I (1) main: hi\r\n")
    assert lg.path.name.startswith("dhoop_") and lg.path.suffix == ".csv"
    assert lg.raw_path.read_text() == "I (1) main: hi\n"
    d = dict(zip(*rows(lg.path)[:2]))
    assert d["extra"] == "temp=31.5"
    lg.close()


def test_host_time_s_is_monotonic_from_start(tmp_path):
    lg = CsvLogger(tmp_path, name="m.csv")
    s = parse_line(NORMAL).sample
    for _ in range(5):
        lg.write_sample(s, "serial")
        time.sleep(0.01)
    lg.close()
    ts = [float(r[1]) for r in rows(lg.path)[1:]]
    assert ts == sorted(ts) and 0 <= ts[0] < 1.0 and ts[-1] - ts[0] >= 0.03


def test_hub_counts_logs_and_never_logs_text_as_data(tmp_path):
    hub = DataHub()
    lg = CsvLogger(tmp_path, name="h.csv", raw_text=True)
    hub.start_logging(lg)
    for line in ["ESP-ROM:esp32s3-20210327", "I (296) main: IMU @0x68 WHO_AM_I=0x70",
                 NORMAL[10:], NORMAL, NORMAL, "", "r:1,0,36,0,0,1,0"]:
        hub.feed_line(line, "serial")
    hub.mark_event("finger on")
    hub.stop_logging()
    assert (hub.data_lines, hub.log_lines, hub.text_lines, hub.malformed) == (3, 1, 1, 1)
    assert hub.lines_total == 6  # the empty line isn't counted
    r = rows(lg.path)
    assert len(r) == 1 + 3 + 1
    assert [row[-2] for row in r[1:]] == ["", "", "", "finger on"]
    assert "WHO_AM_I" in lg.raw_path.read_text()
    d = hub.drain()
    assert len(d.samples) == 3 and d.events[0].label == "finger on"
    assert any(k == "log" for k, _ in d.console)
    assert hub.drain().samples == []


def test_hub_gap_counts_lost_lines_but_not_across_reconnect():
    hub = DataHub()
    s = parse_line(NORMAL).sample

    def feed_at(t):
        x = Sample("normal", dict(s.values), dict(s.tokens), t=t)
        with hub._lock:
            hub._accept(x, "serial", time.monotonic())

    feed_at(0.0)
    feed_at(0.04)
    feed_at(0.20)  # 3 lines missing (estimate tolerates 1 line of jitter)
    assert hub.gaps_lost == 2
    feed_at(0.40)  # 4 more missing
    assert hub.gaps_lost == 6
    hub.connection_started()
    feed_at(5.0)
    assert hub.gaps_lost == 6
    for k in range(1, 50):  # bursty but complete delivery: nothing lost
        feed_at(5.0 + k * 0.04 + (0.03 if k % 5 == 0 else 0.0))
    assert hub.gaps_lost == 6


def test_hub_reset_changes_generation_and_watch_bpm():
    hub = DataHub()
    g = hub.generation
    hub.feed_line(NORMAL, "serial")
    hub.mark_event("watch_bpm=70")
    assert hub.stats.last_watch_bpm == 70 and hub.stats.last_watch_band_bpm == 72
    hub.reset_session()
    assert hub.generation != g and hub.data_lines == 0 and hub.stats.normal_samples == 0


def mk(**kw):
    v = dict(zip(NORMAL_FIELDS, [0.0] * len(NORMAL_FIELDS)))
    v.update(kw)
    return Sample("normal", v)


def test_stats_quality_steps_cadence():
    st = SessionStats()
    st.add(mk(bpm=0, q=0, ir_k=3, steps=100))
    st.add(mk(bpm=60, q=80, ir_k=120, steps=105, act=2, spm=100))
    st.add(mk(bpm=200, q=10, ir_k=120, steps=110, act=2, spm=110))  # low quality: ignored for BPM
    st.add(mk(bpm=70, q=50, ir_k=120, steps=3, act=3, spm=150))  # board restarted: +3
    assert (st.bpm_min, st.bpm_max, st.bpm_avg) == (60, 70, 65)
    assert st.valid_fraction == 0.75 and st.skin_fraction == 0.75
    assert st.session_steps == 5 + 5 + 3
    assert st.cadence_avg == (100 + 110 + 150) / 3
    assert st.activity_samples == {0: 1, 1: 0, 2: 2, 3: 1}


def test_series_buffer_caps_and_windows():
    b = SeriesBuffer(("a",), capacity=100)
    for i in range(0, 1000, 10):
        b.extend([Sample("normal", {"a": float(j)}, t=j * 0.1) for j in range(i, i + 10)])
    assert b.n <= 200 and b.n >= 100
    assert b.column("a")[-1] == 999 and b.t[-1] == 99.9
    assert all(x < y for x, y in zip(b.t, b.t[1:]))
    i0, i1 = b.window(99.0)
    assert b.t[i0] <= 99.0 < b.t[i0 + 1] + 1e-9 and i1 == b.n
    b.extend([Sample("normal", {"a": 1.0}, t=200.0 + j) for j in range(500)])  # more than capacity at once
    assert b.n == 100 and b.t[-1] == 699.0


def test_peak_decimate_keeps_extremes():
    import numpy as np

    from dhoop_host.ui.plots import peak_decimate

    t = np.arange(30000) * 0.01
    y = np.sin(t)
    y[12345] = 50.0
    y[200] = np.nan
    td, yd = peak_decimate(t, y, 1200)
    assert len(td) <= 1200 and np.nanmax(yd) == 50.0
    assert all(a <= b for a, b in zip(td, td[1:]))
    t2, y2 = peak_decimate(t[:100], y[:100], 1200)
    assert len(t2) == 100
