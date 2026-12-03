"""GUI smoke test on Qt's offscreen platform (no window, no OpenGL)."""
import csv
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
QtWidgets = pytest.importorskip("PySide6.QtWidgets")
from PySide6 import QtCore  # noqa: E402

from dhoop_host.cli import build_parser  # noqa: E402


def pump(app, seconds):
    t0 = time.monotonic()
    while time.monotonic() - t0 < seconds:
        app.processEvents()
        time.sleep(0.01)


def test_main_window_fake_source_logging_markers(tmp_path, monkeypatch):
    from dhoop_host.ui.mainwindow import MainWindow

    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(MainWindow, "_save_settings", lambda self: None)
    args = build_parser().parse_args(["--no-3d", "--log-dir", str(tmp_path)])
    win = MainWindow(args)
    win.show()
    win.source_combo.setCurrentIndex(win.source_combo.findData("fake"))
    win.connect_source()
    win.log_btn.setChecked(True)
    pump(app, 1.2)
    win.mark_preset(0)
    win.mark_watch()
    win.checklist.item(0).setCheckState(QtCore.Qt.CheckState.Checked)
    for i in range(win.window_combo.count()):
        win.window_combo.setCurrentIndex(i)
        pump(app, 0.15)
    win.autoscale.setChecked(True)
    win.pause_btn.setChecked(True)
    pump(app, 0.2)
    win.pause_btn.setChecked(False)
    win.console_data.setChecked(True)
    pump(app, 0.3)
    assert win.plots.normal.buffer.n > 20
    assert len(win.plots.normal.markers) == 3
    assert "yaw" in win.console.toPlainText()
    assert win.save_screenshot(tmp_path / "shot.png") and (tmp_path / "shot.png").stat().st_size > 1000
    win.log_btn.setChecked(False)
    win.close()
    assert win.source is None
    logs = list(tmp_path.glob("dhoop_*.csv"))
    assert len(logs) == 1
    with open(logs[0], newline="") as f:
        rows = list(csv.DictReader(f))
    events = [r["event"] for r in rows if r["event"]]
    assert events[:2] == ["start walking", "watch_bpm=70"] and events[2].startswith("checklist done:")
    assert sum(1 for r in rows if r["yaw"]) > 20


def test_main_window_replay_raw_text(tmp_path, monkeypatch):
    from dhoop_host.ui.mainwindow import MainWindow

    p = tmp_path / "raw.txt"
    p.write_text("I (1) main: x\n" + "".join(f"r:{120000 + i},0,36,0.01,0.02,0.99,0\n" for i in range(300)))
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication([])
    monkeypatch.setattr(MainWindow, "_save_settings", lambda self: None)
    win = MainWindow(build_parser().parse_args(["--no-3d"]))
    assert win.load_replay(str(p))
    win.speed_combo.setCurrentIndex(2)  # max
    win.connect_source()
    pump(app, 0.8)
    assert win.plots.mode == "raw" and win.plots.raw.buffer.n == 300
    win.close()
