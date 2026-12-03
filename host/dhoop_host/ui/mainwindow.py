"""Main window: connection, logging, markers, stats | plots | 3D, values, console."""
from __future__ import annotations

import math
import threading
import time
from pathlib import Path

from PySide6 import QtCore, QtGui, QtWidgets

from ..hub import DataHub
from ..logger import CsvLogger, default_log_dir, timestamped_name
from ..mesh import default_mesh_path
from ..protocol import ACTIVITY_NAMES, QUALITY_MIN, SKIN_IR_K
from ..sources.fake import FakeSource
from ..sources.replay import ReplaySource, load_recording
from .plots import PlotPanel
from .view3d import HousingView

SOURCES = [("serial", "USB serial"), ("ble", "Bluetooth LE"), ("fake", "Simulated band"),
           ("fake-raw", "Simulated band (raw mode)"), ("replay", "Replay a file")]
DEFAULT_PRESETS = ["start walking", "stop", "finger on", "finger off", "start running",
                   "sitting still", "wrist on", "rotate test"]
LAB_CHECKLIST = [
    "Board still on the table 10 s (gyro calibration)",
    "Finger on sensor 30 s; log Apple Watch BPM",
    "Band on wrist, sitting still 60 s; log watch BPM twice",
    "Walk 50 counted steps, then stop",
    "Run / jog 30 s; log watch BPM",
    "Rotate the band 90 deg about each axis (check 3D)",
    "Zero yaw (BLE), turn 90 deg left and back",
    "Take the band off (ir_k drops below 20)",
]
SPEEDS = [("1x", 1.0), ("4x", 4.0), ("max", 0.0)]
WINDOWS = [("10 s", 10.0), ("60 s", 60.0), ("5 min", 300.0)]
ANGLES = ["0", "90", "180", "270"]


def orientation_of(s):
    """(yaw, pitch, roll) for the 3D view: firmware angles, or tilt from the
    accelerometer in raw mode (same formulas as the firmware; no yaw)."""
    if s is None:
        return None
    if s.kind == "normal":
        ypr = (s.get("yaw"), s.get("pitch"), s.get("roll"))
    else:
        ax, ay, az = s.get("ax"), s.get("ay"), s.get("az")
        ypr = (0.0, math.degrees(math.atan2(-ax, math.hypot(ay, az))), math.degrees(math.atan2(ay, az)))
    return ypr if all(v == v for v in ypr) else None


def _fmt(v, spec="{:.0f}", none="-"):
    return none if v is None else spec.format(v)


class MainWindow(QtWidgets.QMainWindow):
    def __init__(self, args):
        super().__init__()
        self.args = args
        self.settings = QtCore.QSettings("Dhoop", "DhoopHost")
        self.hub = DataHub()
        self.source = None
        self.recording = None
        self.generation = self.hub.generation
        self._ble_scan_result = None
        self._ble_devices = []
        self.console_lines = 0
        self.setWindowTitle("Dhoop band test host")
        self.resize(1560, 940)

        self.plots = PlotPanel()
        mesh = Path(args.mesh) if args.mesh else default_mesh_path()
        self.view3d = HousingView(mesh, enable_gl=not args.no_3d)

        left = self._build_left()
        center = self._build_center()
        right = self._build_right()
        split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        split.addWidget(left)
        split.addWidget(center)
        split.addWidget(right)
        split.setStretchFactor(0, 0)
        split.setStretchFactor(1, 1)
        split.setStretchFactor(2, 0)
        split.setSizes([330, 800, 430])
        self.setCentralWidget(split)
        self.statusBar().showMessage(self.view3d.mesh_info or self.view3d.message)

        self._install_shortcuts()
        self._load_settings()
        self.refresh_ports()

        self.timer = QtCore.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(33)
        self._last_status = 0.0
        QtCore.QTimer.singleShot(800, self.view3d.check_gl)

    # ================= layout =================
    def _group(self, title):
        box = QtWidgets.QGroupBox(title)
        return box

    def _build_left(self):
        panel = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(panel)
        v.setContentsMargins(6, 6, 6, 6)
        v.addWidget(self._build_connection())
        v.addWidget(self._build_logging())
        v.addWidget(self._build_markers())
        v.addStretch(1)
        scroll = QtWidgets.QScrollArea()
        scroll.setWidget(panel)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(320)
        return scroll

    def _build_connection(self):
        box = self._group("Connection")
        g = QtWidgets.QGridLayout(box)
        self.source_combo = QtWidgets.QComboBox()
        for key, label in SOURCES:
            self.source_combo.addItem(label, key)
        self.source_combo.currentIndexChanged.connect(self._source_changed)
        g.addWidget(QtWidgets.QLabel("Source"), 0, 0)
        g.addWidget(self.source_combo, 0, 1, 1, 2)

        self.port_combo = QtWidgets.QComboBox()
        self.port_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.port_combo.setMinimumContentsLength(14)
        self.port_refresh = QtWidgets.QPushButton("Refresh")
        self.port_refresh.clicked.connect(self.refresh_ports)
        self.port_row = [QtWidgets.QLabel("Port"), self.port_combo, self.port_refresh]

        self.ble_combo = QtWidgets.QComboBox()
        self.ble_combo.addItem("Auto: first device named Dhoop", None)
        self.ble_combo.setSizeAdjustPolicy(QtWidgets.QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.ble_combo.setMinimumContentsLength(14)
        self.ble_scan = QtWidgets.QPushButton("Scan")
        self.ble_scan.clicked.connect(self.scan_ble)
        self.ble_row = [QtWidgets.QLabel("Device"), self.ble_combo, self.ble_scan]

        self.replay_label = QtWidgets.QLabel("(no file)")
        self.replay_label.setWordWrap(True)
        self.replay_label.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,
                                        QtWidgets.QSizePolicy.Policy.Preferred)
        self.replay_open = QtWidgets.QPushButton("Open...")
        self.replay_open.clicked.connect(self.open_replay)
        self.replay_row = [QtWidgets.QLabel("File"), self.replay_label, self.replay_open]
        self.speed_combo = QtWidgets.QComboBox()
        for label, sp in SPEEDS:
            self.speed_combo.addItem(label, sp)
        self.speed_combo.currentIndexChanged.connect(self._speed_changed)
        self.replay_pause = QtWidgets.QPushButton("Pause")
        self.replay_pause.setCheckable(True)
        self.replay_pause.toggled.connect(self._replay_pause)
        self.replay_row2 = [QtWidgets.QLabel("Speed"), self.speed_combo, self.replay_pause]
        for row, widgets in ((1, self.port_row), (2, self.ble_row), (3, self.replay_row), (4, self.replay_row2)):
            for col, w in enumerate(widgets):
                g.addWidget(w, row, col)

        self.connect_btn = QtWidgets.QPushButton("Connect")
        self.connect_btn.setDefault(True)
        self.connect_btn.clicked.connect(self.connect_source)
        self.disconnect_btn = QtWidgets.QPushButton("Disconnect")
        self.disconnect_btn.clicked.connect(self.disconnect_source)
        self.auto_reconnect = QtWidgets.QCheckBox("Auto-reconnect")
        self.auto_reconnect.setChecked(True)
        g.addWidget(self.connect_btn, 5, 0, 1, 2)
        g.addWidget(self.disconnect_btn, 5, 2)
        g.addWidget(self.auto_reconnect, 6, 0, 1, 2)
        self.zero_btn = QtWidgets.QPushButton("Zero yaw")
        self.zero_btn.setToolTip("Writes 'z' to the band over BLE (the firmware ignores serial input)")
        self.zero_btn.clicked.connect(self.zero_yaw)
        g.addWidget(self.zero_btn, 6, 2)

        self.status_label = QtWidgets.QLabel("Not connected")
        self.status_label.setWordWrap(True)
        self.status_label.setStyleSheet("font-weight: 600;")
        g.addWidget(self.status_label, 7, 0, 1, 3)
        self.link_labels = {}
        grid = QtWidgets.QGridLayout()
        names = [("rate", "lines/s"), ("age", "last line"), ("mode", "mode"), ("data", "data lines"),
                 ("log", "log/text"), ("bad", "malformed"), ("lost", "est. lost"), ("hrs", "HRS BPM")]
        for i, (key, label) in enumerate(names):
            lab = QtWidgets.QLabel(label)
            lab.setStyleSheet("color: palette(mid);")
            val = QtWidgets.QLabel("-")
            grid.addWidget(lab, i // 2, (i % 2) * 2)
            grid.addWidget(val, i // 2, (i % 2) * 2 + 1)
            self.link_labels[key] = val
        g.addLayout(grid, 8, 0, 1, 3)
        g.setColumnStretch(1, 1)
        return box

    def _build_logging(self):
        box = self._group("CSV logging")
        g = QtWidgets.QGridLayout(box)
        self.log_dir = QtWidgets.QLineEdit(str(default_log_dir()))
        self.log_dir.setReadOnly(True)
        self.log_dir.setCursorPosition(0)
        self.log_dir.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored, QtWidgets.QSizePolicy.Policy.Fixed)
        browse = QtWidgets.QPushButton("...")
        browse.setFixedWidth(32)
        browse.clicked.connect(self.choose_log_dir)
        g.addWidget(QtWidgets.QLabel("Folder"), 0, 0)
        g.addWidget(self.log_dir, 0, 1)
        g.addWidget(browse, 0, 2)
        self.raw_txt = QtWidgets.QCheckBox("Also save every received line (_raw.txt)")
        self.raw_txt.setChecked(True)
        g.addWidget(self.raw_txt, 1, 0, 1, 3)
        self.log_btn = QtWidgets.QPushButton("Start logging")
        self.log_btn.setCheckable(True)
        self.log_btn.toggled.connect(self.toggle_logging)
        g.addWidget(self.log_btn, 2, 0, 1, 3)
        self.log_info = QtWidgets.QLabel("Not logging")
        self.log_info.setWordWrap(True)
        g.addWidget(self.log_info, 3, 0, 1, 3)
        g.setColumnStretch(1, 1)
        return box

    def _build_markers(self):
        box = self._group("Event markers  (Space = mark, keys 1-8)")
        outer = QtWidgets.QVBoxLayout(box)
        outer.setContentsMargins(4, 4, 4, 4)
        tabs = QtWidgets.QTabWidget()
        outer.addWidget(tabs)
        page = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(page)
        tabs.addTab(page, "Markers")
        grid = QtWidgets.QGridLayout()
        self.preset_buttons = []
        for i in range(8):
            b = QtWidgets.QPushButton()
            b.clicked.connect(lambda _=False, i=i: self.mark_preset(i))
            grid.addWidget(b, i // 2, i % 2)
            self.preset_buttons.append(b)
        v.addLayout(grid)
        row = QtWidgets.QHBoxLayout()
        self.custom_event = QtWidgets.QLineEdit()
        self.custom_event.setPlaceholderText("custom label, Enter")
        self.custom_event.returnPressed.connect(self.mark_custom)
        mark = QtWidgets.QPushButton("Mark")
        mark.clicked.connect(self.mark_custom)
        edit = QtWidgets.QPushButton("Edit keys...")
        edit.clicked.connect(self.edit_presets)
        row.addWidget(self.custom_event, 1)
        row.addWidget(mark)
        row.addWidget(edit)
        v.addLayout(row)
        row2 = QtWidgets.QHBoxLayout()
        row2.addWidget(QtWidgets.QLabel("Watch BPM"))
        self.watch_bpm = QtWidgets.QSpinBox()
        self.watch_bpm.setRange(30, 230)
        self.watch_bpm.setValue(70)
        self.watch_bpm.lineEdit().returnPressed.connect(self.mark_watch)
        row2.addWidget(self.watch_bpm)
        wb = QtWidgets.QPushButton("Log reference")
        wb.setToolTip("Writes event watch_bpm=<value> (e.g. an Apple Watch reading) next to the band's BPM")
        wb.clicked.connect(self.mark_watch)
        row2.addWidget(wb, 1)
        v.addLayout(row2)
        v.addStretch(1)
        page2 = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(page2)
        tabs.addTab(page2, "Lab checklist")
        v.addWidget(QtWidgets.QLabel("Ticking an item writes it to the CSV as an event."))
        self.checklist = QtWidgets.QListWidget()
        for text in LAB_CHECKLIST:
            it = QtWidgets.QListWidgetItem(text)
            it.setFlags(it.flags() | QtCore.Qt.ItemFlag.ItemIsUserCheckable)
            it.setCheckState(QtCore.Qt.CheckState.Unchecked)
            self.checklist.addItem(it)
        self.checklist.setWordWrap(True)
        self.checklist.setHorizontalScrollBarPolicy(QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        rows = self.checklist.sizeHintForRow(0) * len(LAB_CHECKLIST) + 6
        self.checklist.setFixedHeight(max(120, rows))
        self.checklist.itemChanged.connect(self._check_item)
        v.addWidget(self.checklist)
        return box

    def _build_stats(self):
        box = self._group("Session stats")
        g = QtWidgets.QGridLayout(box)
        g.setVerticalSpacing(3)
        self.stat_labels = {}
        layout = [  # (key, label, row, col, value column span)
            ("bpm", "BPM min/avg/max", 0, 0, 3), ("valid", "valid BPM", 1, 0, 1), ("skin", "on skin", 1, 2, 1),
            ("steps", "steps", 2, 0, 1), ("cad", "avg cadence", 2, 2, 1),
            ("acts", "still/mov/walk/run", 3, 0, 3), ("watch", "watch vs band", 4, 0, 1),
            ("dur", "duration", 4, 2, 1), ("rate", "line rate", 5, 0, 1),
        ]
        for key, label, r, c, span in layout:
            lab = QtWidgets.QLabel(label)
            lab.setStyleSheet("color: palette(mid);")
            val = QtWidgets.QLabel("-")
            val.setTextInteractionFlags(QtCore.Qt.TextInteractionFlag.TextSelectableByMouse)
            g.addWidget(lab, r, c)
            g.addWidget(val, r, c + 1, 1, span)
            self.stat_labels[key] = val
        reset = QtWidgets.QPushButton("Reset session")
        reset.setToolTip("Clears plots, stats and counters (not the CSV)")
        reset.clicked.connect(self.reset_session)
        g.addWidget(reset, 5, 2, 1, 2)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)
        return box

    def _build_center(self):
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(0, 6, 0, 0)
        bar = QtWidgets.QHBoxLayout()
        bar.addWidget(QtWidgets.QLabel("Window"))
        self.window_combo = QtWidgets.QComboBox()
        for label, s in WINDOWS:
            self.window_combo.addItem(label, s)
        self.window_combo.currentIndexChanged.connect(
            lambda _: self.plots.set_window(self.window_combo.currentData()))
        bar.addWidget(self.window_combo)
        self.pause_btn = QtWidgets.QPushButton("Pause plots (P)")
        self.pause_btn.setCheckable(True)
        self.pause_btn.toggled.connect(lambda on: setattr(self.plots, "paused", on))
        bar.addWidget(self.pause_btn)
        self.autoscale = QtWidgets.QCheckBox("Autoscale Y")
        self.autoscale.toggled.connect(self.plots.set_autoscale)
        bar.addWidget(self.autoscale)
        bar.addStretch(1)
        self.mode_label = QtWidgets.QLabel("")
        bar.addWidget(self.mode_label)
        shot = QtWidgets.QPushButton("Save PNG")
        shot.setToolTip("Screenshot of the whole window into the log folder")
        shot.clicked.connect(lambda: self.save_screenshot())
        bar.addWidget(shot)
        v.addLayout(bar)
        v.addWidget(self.plots, 1)
        return w

    def _build_right(self):
        w = QtWidgets.QWidget()
        v = QtWidgets.QVBoxLayout(w)
        v.setContentsMargins(4, 6, 6, 6)
        box3d = self._group("Housing (live orientation)")
        b = QtWidgets.QVBoxLayout(box3d)
        b.addWidget(self.view3d, 1)
        mount = QtWidgets.QHBoxLayout()
        mount.addWidget(QtWidgets.QLabel("Mount offset"))
        self.mount_combos = []
        for axis in "XYZ":
            mount.addWidget(QtWidgets.QLabel(axis))
            cb = QtWidgets.QComboBox()
            cb.addItems(ANGLES)
            cb.setToolTip(f"Rotate the housing about its {axis} axis before applying the IMU angles")
            cb.currentIndexChanged.connect(self._mount_changed)
            mount.addWidget(cb)
            self.mount_combos.append(cb)
        mount.addStretch(1)
        b.addLayout(mount)
        btns = QtWidgets.QHBoxLayout()
        neutral = QtWidgets.QPushButton("Set as neutral")
        neutral.setToolTip("Show the current pose as the upright reference pose")
        neutral.clicked.connect(self.view3d.set_neutral)
        clear = QtWidgets.QPushButton("Clear neutral")
        clear.clicked.connect(self.view3d.clear_neutral)
        zero = QtWidgets.QPushButton("Zero yaw")
        zero.clicked.connect(self.zero_yaw)
        for x in (neutral, clear, zero):
            btns.addWidget(x)
        b.addLayout(btns)
        self.ypr_label = QtWidgets.QLabel("yaw -  pitch -  roll -")
        self.ypr_label.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        b.addWidget(self.ypr_label)
        v.addWidget(box3d, 5)

        vals = self._group("Now")
        g = QtWidgets.QGridLayout(vals)
        self.big_bpm = QtWidgets.QLabel("--")
        f = self.big_bpm.font()
        f.setPointSize(30)
        f.setBold(True)
        self.big_bpm.setFont(f)
        self.big_bpm.setStyleSheet("color: #f07f13;")
        g.addWidget(self.big_bpm, 0, 0, 2, 1)
        self.now_labels = {}
        for i, key in enumerate(["q", "ir_k", "act", "steps"]):
            lab = QtWidgets.QLabel("-")
            g.addWidget(lab, i // 2, 1 + i % 2)
            self.now_labels[key] = lab
        g.setColumnStretch(0, 1)
        v.addWidget(vals, 0)
        v.addWidget(self._build_stats(), 0)

        con = self._group("Console")
        c = QtWidgets.QVBoxLayout(con)
        row = QtWidgets.QHBoxLayout()
        self.console_filter = QtWidgets.QLineEdit()
        self.console_filter.setPlaceholderText("filter (substring)")
        row.addWidget(self.console_filter, 1)
        self.console_data = QtWidgets.QCheckBox("data")
        self.console_data.setToolTip("Also show data lines (25-100 per second)")
        row.addWidget(self.console_data)
        self.console_pause = QtWidgets.QCheckBox("hold")
        row.addWidget(self.console_pause)
        clr = QtWidgets.QPushButton("Clear")
        row.addWidget(clr)
        c.addLayout(row)
        self.console = QtWidgets.QPlainTextEdit()
        self.console.setReadOnly(True)
        self.console.setMaximumBlockCount(3000)
        self.console.setLineWrapMode(QtWidgets.QPlainTextEdit.LineWrapMode.NoWrap)
        mono = QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.FixedFont)
        mono.setPointSize(max(8, mono.pointSize() - 1))
        self.console.setFont(mono)
        clr.clicked.connect(self.console.clear)
        c.addWidget(self.console, 1)
        v.addWidget(con, 3)
        w.setMinimumWidth(400)
        return w

    # ================= settings / shortcuts =================
    def _install_shortcuts(self):
        def sc(key, fn):
            s = QtGui.QShortcut(QtGui.QKeySequence(key), self)
            s.activated.connect(fn)

        sc(QtCore.Qt.Key.Key_Space, lambda: self.mark("mark"))
        for i in range(8):
            sc(getattr(QtCore.Qt.Key, f"Key_{i + 1}"), lambda i=i: self.mark_preset(i))
        sc(QtCore.Qt.Key.Key_P, self.pause_btn.toggle)
        sc(QtGui.QKeySequence.StandardKey.Save, lambda: self.save_screenshot())

    def _load_settings(self):
        s = self.settings
        presets = s.value("presets", DEFAULT_PRESETS)
        if not isinstance(presets, list) or len(presets) != 8:
            presets = DEFAULT_PRESETS
        self.presets = list(presets)
        self._update_preset_buttons()
        if self.args.log_dir:
            self.log_dir.setText(str(Path(self.args.log_dir).resolve()))
        elif s.value("log_dir"):
            self.log_dir.setText(str(s.value("log_dir")))
        mount = s.value("mount", ["90", "0", "0"])
        for cb, val in zip(self.mount_combos, mount if isinstance(mount, list) else ["90", "0", "0"]):
            cb.setCurrentText(str(val))
        self._mount_changed()
        src = s.value("source", "serial")
        idx = self.source_combo.findData(src)
        self.source_combo.setCurrentIndex(max(0, idx))
        self.window_combo.setCurrentIndex(int(s.value("window_index", 0) or 0))
        self._source_changed()

    def _save_settings(self):
        s = self.settings
        s.setValue("presets", self.presets)
        s.setValue("log_dir", self.log_dir.text())
        s.setValue("mount", [cb.currentText() for cb in self.mount_combos])
        s.setValue("source", self.source_combo.currentData())
        s.setValue("window_index", self.window_combo.currentIndex())

    def _update_preset_buttons(self):
        for i, b in enumerate(self.preset_buttons):
            b.setText(f"{i + 1}  {self.presets[i]}")

    # ================= connection =================
    def _source_changed(self, *_):
        key = self.source_combo.currentData()
        for w in self.port_row:
            w.setVisible(key == "serial")
        for w in self.ble_row:
            w.setVisible(key == "ble")
        for w in self.replay_row + self.replay_row2:
            w.setVisible(key == "replay")

    def refresh_ports(self):
        from ..sources.serial_src import list_ports

        current = self.port_combo.currentData()
        self.port_combo.clear()
        self.port_combo.addItem("Auto (Espressif 303A:1001)", None)
        try:
            for p in list_ports():
                self.port_combo.addItem(p.label, p.device)
        except Exception as exc:
            self.log_console(f"port list failed: {exc}")
        i = self.port_combo.findData(current)
        self.port_combo.setCurrentIndex(max(0, i))

    def scan_ble(self):
        from ..sources.ble_src import scan_devices

        if self._ble_scan_result is not None:
            return
        self.ble_scan.setEnabled(False)
        self.ble_scan.setText("Scanning...")
        self._ble_scan_result = []

        def work():
            try:
                self._ble_devices = scan_devices(5.0)
                self._ble_scan_result = "done"
            except Exception as exc:  # Bluetooth off, no permission, no adapter
                self._ble_devices = []
                self._ble_scan_result = f"BLE scan failed: {exc}"

        threading.Thread(target=work, daemon=True).start()

    def _finish_ble_scan(self):
        res = self._ble_scan_result
        if not isinstance(res, str):
            return
        self._ble_scan_result = None
        self.ble_scan.setEnabled(True)
        self.ble_scan.setText("Scan")
        if res != "done":
            self.log_console(res)
        while self.ble_combo.count() > 1:
            self.ble_combo.removeItem(1)
        for d in self._ble_devices:
            self.ble_combo.addItem(d.label, d.address)
        if self._ble_devices:
            self.ble_combo.setCurrentIndex(1)
        self.log_console(f"BLE scan: {len(self._ble_devices)} Dhoop device(s) found")

    def open_replay(self):
        path, _ = QtWidgets.QFileDialog.getOpenFileName(
            self, "Open recording", self.log_dir.text(), "Recordings (*.csv *.txt *.log);;All files (*)")
        if path:
            self.load_replay(path)

    def load_replay(self, path):
        try:
            self.recording = load_recording(path)
        except Exception as exc:
            QtWidgets.QMessageBox.warning(self, "Replay", f"Can't read {path}:\n{exc}")
            return False
        rec = self.recording
        self.replay_label.setText(f"{Path(path).name}\n{rec.fmt}, {len(rec.samples)} samples, {rec.duration:.0f} s")
        self.source_combo.setCurrentIndex(self.source_combo.findData("replay"))
        return True

    def connect_source(self):
        self.disconnect_source()
        key = self.source_combo.currentData()
        hub = self.hub
        if key == "replay":
            if self.recording is None:
                self.open_replay()
                if self.recording is None:
                    return
            hub.reset_session(replay=True)
            self.source = ReplaySource(hub, self.recording, speed=self.speed_combo.currentData())
            self.replay_pause.setChecked(False)
        else:
            if hub.replay_mode:
                hub.reset_session(replay=False)
            auto = self.auto_reconnect.isChecked()
            if key == "serial":
                from ..sources.serial_src import SerialSource

                self.source = SerialSource(hub, port=self.port_combo.currentData(), auto_reconnect=auto)
            elif key == "ble":
                from ..sources.ble_src import BleSource

                self.source = BleSource(hub, address=self.ble_combo.currentData(), auto_reconnect=auto)
            else:
                self.source = FakeSource(hub, raw=(key == "fake-raw"),
                                         start=getattr(self.args, "fake_start", 0.0) or 0.0)
        hub.source_name = self.source.name
        self.source.start()
        self.log_console(f"started source: {self.source.name}")

    def disconnect_source(self):
        src, self.source = self.source, None
        if src is not None:
            src.stop()
            self.log_console(f"stopped source: {src.name}")

    def _speed_changed(self, *_):
        if isinstance(self.source, ReplaySource):
            self.source.set_speed(self.speed_combo.currentData())

    def _replay_pause(self, on):
        if isinstance(self.source, ReplaySource):
            self.source.paused = on

    def _mount_changed(self, *_):
        if len(self.mount_combos) == 3:
            self.view3d.set_mount(*(float(cb.currentText()) for cb in self.mount_combos))

    def zero_yaw(self):
        src = self.source
        if src is not None and src.can_zero_yaw and src.zero_yaw():
            self.hub.mark_event("zero_yaw")
        else:
            self.log_console("Zero yaw needs a BLE (or simulated) connection; the firmware ignores serial input.")

    # ================= logging =================
    def choose_log_dir(self):
        d = QtWidgets.QFileDialog.getExistingDirectory(self, "Log folder", self.log_dir.text())
        if d:
            self.log_dir.setText(d)

    def toggle_logging(self, on):
        if on:
            try:
                logger = CsvLogger(self.log_dir.text(), raw_text=self.raw_txt.isChecked())
            except OSError as exc:
                QtWidgets.QMessageBox.warning(self, "Logging", f"Can't create the log file:\n{exc}")
                self.log_btn.setChecked(False)
                return
            self.hub.start_logging(logger)
            self.log_btn.setText("Stop logging")
            self.log_console(f"logging to {logger.path}")
        else:
            logger = self.hub.stop_logging()
            self.log_btn.setText("Start logging")
            if logger:
                self.log_info.setText(f"Saved {logger.path.name}: {logger.rows} rows, {logger.events} events")
                self.log_console(f"saved {logger.path}")

    # ================= markers =================
    def mark(self, label):
        label = label.strip()
        if label:
            self.hub.mark_event(label)

    def mark_preset(self, i):
        self.mark(self.presets[i])

    def mark_custom(self):
        self.mark(self.custom_event.text())
        self.custom_event.clear()

    def mark_watch(self):
        self.mark(f"watch_bpm={self.watch_bpm.value()}")

    def _check_item(self, item):
        state = "done" if item.checkState() == QtCore.Qt.CheckState.Checked else "undone"
        self.mark(f"checklist {state}: {item.text()}")

    def edit_presets(self):
        text, ok = QtWidgets.QInputDialog.getMultiLineText(
            self, "Marker keys", "One label per line for keys 1-8:", "\n".join(self.presets))
        if ok:
            lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
            self.presets = (lines + DEFAULT_PRESETS)[:8] if len(lines) < 8 else lines[:8]
            self._update_preset_buttons()

    # ================= misc =================
    def reset_session(self):
        self.hub.reset_session()

    def log_console(self, text):
        self.hub.console(text, "host")

    def save_screenshot(self, path=None):
        if path is None:
            folder = Path(self.log_dir.text())
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / timestamped_name("dhoop_screen", ".png")
        ok = self.grab().save(str(path))
        self.log_console(f"screenshot {'saved' if ok else 'FAILED'}: {path}")
        return ok

    # ================= the 30 fps timer =================
    def tick(self):
        d = self.hub.drain()
        if d.generation != self.generation:
            self.generation = d.generation
            self.plots.clear()
        if d.samples:
            self.plots.add_samples(d.samples)
        for ev in d.events:
            self.plots.add_marker(ev.t, ev.label)
        self._append_console(d.console)
        self.plots.redraw(self.hub.clock())

        last = self.hub.last_sample
        ypr = orientation_of(last)
        if ypr is not None:
            self.view3d.set_orientation(*ypr)
            note = "   (tilt from accel, raw mode)" if last.kind == "raw" else ""
            self.ypr_label.setText(f"yaw {ypr[0]:6.1f}   pitch {ypr[1]:6.1f}   roll {ypr[2]:6.1f}{note}")
        now = time.monotonic()
        if now - self._last_status > 0.25:
            self._last_status = now
            self._update_status(last)
        if self._ble_scan_result is not None:
            self._finish_ble_scan()

    def _append_console(self, entries):
        if not entries or self.console_pause.isChecked():
            return
        flt = self.console_filter.text().strip().lower()
        show_data = self.console_data.isChecked()
        out = []
        for kind, text in entries:
            if kind in ("normal", "raw") and not show_data:
                continue
            if flt and flt not in text.lower():
                continue
            prefix = {"malformed": "!! ", "log": "", "text": "", "event": ">> ", "host": "-- "}.get(kind, "")
            out.append(prefix + text)
        if out:
            self.console.appendPlainText("\n".join(out[-500:]))

    def _update_status(self, last):
        hub = self.hub
        connected = hub.connected
        self.status_label.setText(hub.status_text)
        self.status_label.setStyleSheet(f"font-weight: 600; color: {'#2a9d4b' if connected else '#c0392b'};")
        L = self.link_labels
        L["rate"].setText(f"{hub.line_rate():.1f}")
        age = hub.last_line_age()
        L["age"].setText("-" if age is None else (f"{age * 1000:.0f} ms" if age < 2 else f"{age:.0f} s ago"))
        L["mode"].setText(hub.mode or "-")
        L["data"].setText(str(hub.data_lines))
        L["log"].setText(f"{hub.log_lines}/{hub.text_lines}")
        L["bad"].setText(str(hub.malformed))
        L["lost"].setText(str(hub.gaps_lost))
        L["hrs"].setText("-" if hub.hrs_bpm is None else str(hub.hrs_bpm))
        src = self.source
        self.zero_btn.setEnabled(bool(src and src.can_zero_yaw))
        self.disconnect_btn.setEnabled(src is not None)
        if isinstance(src, ReplaySource):
            self.mode_label.setText(f"replay {100 * src.position:.0f}%")
        else:
            self.mode_label.setText("raw debug firmware" if hub.mode == "raw" else "")

        lg = hub.logger
        if lg is not None:
            self.log_info.setText(f"Logging: {lg.path.name}\n{lg.rows} rows, {lg.events} events")

        st = hub.stats
        S = self.stat_labels
        S["dur"].setText(f"{st.duration:.0f} s")
        S["bpm"].setText(f"{_fmt(st.bpm_min)} / {_fmt(st.bpm_avg, '{:.1f}')} / {_fmt(st.bpm_max)}"
                         f"   (samples with q >= {QUALITY_MIN})")
        vf = st.valid_fraction
        S["valid"].setText("-" if vf is None else f"{100 * vf:.0f} % of time")
        S["skin"].setToolTip(f"share of samples with ir_k > {SKIN_IR_K:.0f}")
        S["skin"].setText(f"{100 * st.skin_fraction:.0f} %" if st.skin_fraction is not None else "-")
        S["steps"].setText(str(st.session_steps))
        S["cad"].setText(_fmt(st.cadence_avg, "{:.0f} spm"))
        total = sum(st.activity_samples.values()) or 1
        S["acts"].setText(" / ".join(f"{100 * st.activity_samples[k] / total:.0f}" for k in range(4)) + " %")
        S["rate"].setText(f"{hub.line_rate():.1f} lines/s")
        if st.last_watch_bpm is not None:
            band = st.last_watch_band_bpm or 0
            diff = f" ({band - st.last_watch_bpm:+.0f})" if band else ""
            S["watch"].setText(f"{st.last_watch_bpm:.0f} vs {band:.0f}{diff}")

        if last is not None and last.kind == "normal":
            bpm = last.get("bpm", 0)
            self.big_bpm.setText(f"{bpm:.0f} BPM" if bpm > 0 else "-- BPM")
            N = self.now_labels
            N["q"].setText(f"quality {last.get('q', 0):.0f}")
            irk = last.get("ir_k", 0)
            N["ir_k"].setText(f"IR {irk:.1f}k {'(skin)' if irk > SKIN_IR_K else '(off)'}")
            N["act"].setText(ACTIVITY_NAMES.get(int(last.get("act", 0)), "?") +
                             (f" {last.get('spm', 0):.0f} spm" if last.get("spm", 0) else ""))
            N["steps"].setText(f"steps {last.get('steps', 0):.0f}")
        elif last is not None:
            self.big_bpm.setText("raw")
            N = self.now_labels
            N["q"].setText(f"IR {last.get('ir', 0):.0f}")
            N["ir_k"].setText(f"LED code {last.get('led', 0):.0f}")
            N["act"].setText("moving" if last.get("moving", 0) else "still")
            N["steps"].setText(f"cadence {last.get('cadence', 0):.0f}")

    def closeEvent(self, ev):
        if not self.args.screenshot:  # scripted screenshot runs don't change saved settings
            self._save_settings()
        self.disconnect_source()
        self.hub.stop_logging()
        super().closeEvent(ev)
