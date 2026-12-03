"""Live plots (pyqtgraph). Two stacks: normal firmware and raw debug firmware;
the one shown follows the data's mode. Redrawn on a timer, not per line."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pyqtgraph as pg
from PySide6 import QtCore, QtWidgets

from ..buffers import SeriesBuffer
from ..protocol import ACTIVITY_NAMES, NORMAL_FIELDS, NORMAL_RATE_HZ, RAW_FIELDS, RAW_RATE_HZ

MAX_WINDOW_S = 300.0

C = {  # colours readable on light and dark backgrounds
    "orange": "#f07f13", "blue": "#2f6fd6", "green": "#2a9d4b", "red": "#d43c3c",
    "purple": "#8a52c9", "grey": "#808080", "teal": "#1a9aa0",
}


@dataclass
class Curve:
    field: str
    color: str
    name: str
    right: bool = False
    width: float = 1.6
    dash: bool = False
    step: bool = False


@dataclass
class PlotSpec:
    title: str
    curves: list[Curve]
    yrange: tuple[float, float]
    right_range: tuple[float, float] | None = None
    right_label: str = ""
    left_label: str = ""
    height: int = 2
    ticks: dict[int, str] = field(default_factory=dict)
    auto_left: bool = False  # always autoscale the left axis (e.g. a growing step count)


NORMAL_PLOTS = [
    PlotSpec("Pulse waveform", [Curve("pulse", C["red"], "pulse"),
                                Curve("ir_k", C["grey"], "IR (k)", right=True, width=1.2)],
             (-60, 60), right_range=(0, 200), right_label="IR / 1000", height=3),
    PlotSpec("Heart rate and signal quality", [Curve("bpm", C["orange"], "BPM", width=2.4),
                                                Curve("q", C["purple"], "quality", right=True, dash=True)],
             (30, 200), right_range=(0, 100), left_label="BPM", right_label="q 0-100", height=3),
    PlotSpec("Orientation (deg)", [Curve("yaw", C["orange"], "yaw"), Curve("pitch", C["blue"], "pitch"),
                                   Curve("roll", C["green"], "roll")], (-180, 180), height=3),
    PlotSpec("Steps and cadence", [Curve("steps", C["teal"], "steps (board)", width=2),
                                   Curve("spm", C["blue"], "cadence spm", right=True)],
             (0, 100), right_range=(0, 200), right_label="steps/min", height=2, auto_left=True),
    PlotSpec("Activity and motion", [Curve("act", C["green"], "activity", width=2, step=True),
                                     Curve("mot", C["red"], "motion gate", width=1.2, step=True)],
             (-0.3, 3.3), height=2, ticks=ACTIVITY_NAMES),
]

RAW_PLOTS = [
    PlotSpec("Raw IR (counts)", [Curve("ir", C["red"], "ir")], (0, 262144), height=3, auto_left=True),
    PlotSpec("Accelerometer (g)", [Curve("ax", C["orange"], "ax"), Curve("ay", C["blue"], "ay"),
                                   Curve("az", C["green"], "az")], (-2, 2), height=3),
    PlotSpec("LED current, motion, cadence", [Curve("led", C["purple"], "LED code"),
                                              Curve("moving", C["red"], "moving", step=True),
                                              Curve("cadence", C["teal"], "cadence spm", right=True)],
             (0, 260), right_range=(0, 200), right_label="steps/min", height=2, auto_left=True),
]


MAX_POINTS = 1200  # per curve per frame; long windows are min/max decimated


def peak_decimate(t: np.ndarray, y: np.ndarray, max_points: int):
    """Keep each bin's min and max so peaks survive when a long window has
    far more samples than pixels."""
    n = len(t)
    if n <= max_points:
        return t, y
    k = int(np.ceil(n / (max_points / 2)))
    m = n // k * k
    tb, yb = t[n - m:].reshape(-1, k), y[n - m:].reshape(-1, k)
    with np.errstate(invalid="ignore"):
        lo, hi = np.nanargmin(np.where(np.isnan(yb), np.inf, yb), 1), np.nanargmax(np.where(np.isnan(yb), -np.inf, yb), 1)
    first, second = np.minimum(lo, hi), np.maximum(lo, hi)
    rows = np.arange(len(tb))
    td = np.column_stack([tb[rows, first], tb[rows, second]]).ravel()
    yd = np.column_stack([yb[rows, first], yb[rows, second]]).ravel()
    return td, yd


class PlotStack(QtWidgets.QWidget):
    def __init__(self, specs: list[PlotSpec], fields: tuple[str, ...], rate: float, parent=None):
        super().__init__(parent)
        self.specs = specs
        self.buffer = SeriesBuffer(fields, int(MAX_WINDOW_S * rate * 1.3))
        self.glw = pg.GraphicsLayoutWidget()
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.glw)
        self.plots: list[pg.PlotItem] = []
        self.right_vbs: list[pg.ViewBox | None] = []
        self.items: list[tuple[pg.PlotDataItem, Curve]] = []
        self.markers: list[tuple[float, list[pg.InfiniteLine]]] = []
        for row, spec in enumerate(specs):
            p = self.glw.addPlot(row=row, col=0)
            self.glw.ci.layout.setRowStretchFactor(row, spec.height)
            p.setTitle(spec.title, size="10pt", justify="left")
            p.showGrid(x=True, y=True, alpha=0.18)
            p.setMenuEnabled(True)
            p.setClipToView(True)
            p.getAxis("left").setWidth(52)
            if spec.left_label:
                p.setLabel("left", spec.left_label)
            if spec.ticks:
                p.getAxis("left").setTicks([[(k, v) for k, v in spec.ticks.items()]])
            legend = p.addLegend(offset=(6, 2), labelTextSize="8pt", colCount=4)
            legend.setBrush(pg.mkBrush(255, 255, 255, 150))
            if self.plots:
                p.setXLink(self.plots[0])
            vb2 = None
            if any(c.right for c in spec.curves):
                vb2 = pg.ViewBox()
                p.showAxis("right")
                p.scene().addItem(vb2)
                p.getAxis("right").linkToView(vb2)
                p.getAxis("right").setWidth(52)
                if spec.right_label:
                    p.setLabel("right", spec.right_label)
                vb2.setXLink(p)
                vb2.setMouseEnabled(x=False, y=True)

                def sync(_=None, p=p, vb2=vb2):
                    vb2.setGeometry(p.vb.sceneBoundingRect())
                    vb2.linkedViewChanged(p.vb, vb2.XAxis)

                p.vb.sigResized.connect(sync)
                sync()
            else:
                p.getAxis("right").setWidth(52)
                p.showAxis("right")
                p.getAxis("right").setStyle(showValues=False)
            for c in spec.curves:
                pen = pg.mkPen(c.color, width=c.width,
                               style=QtCore.Qt.PenStyle.DashLine if c.dash else QtCore.Qt.PenStyle.SolidLine)
                item = pg.PlotDataItem(pen=pen, name=c.name, connect="finite")
                item.setClipToView(True)
                if c.right and vb2 is not None:
                    vb2.addItem(item)
                    legend.addItem(item, c.name)
                else:
                    p.addItem(item)
                self.items.append((item, c))
            if row < len(specs) - 1:
                p.getAxis("bottom").setStyle(showValues=False)
            else:
                p.setLabel("bottom", "time (s)")
            self.plots.append(p)
            self.right_vbs.append(vb2)
        self.set_autoscale(False)

    def set_autoscale(self, on: bool) -> None:
        for p, vb2, spec in zip(self.plots, self.right_vbs, self.specs):
            if on or spec.auto_left:
                p.enableAutoRange(axis="y")
                p.setAutoVisible(y=True)
            else:
                p.setYRange(*spec.yrange, padding=0.02)
            if vb2 is not None:
                if on:
                    vb2.enableAutoRange(axis="y")
                    vb2.setAutoVisible(y=True)
                elif spec.right_range:
                    vb2.setYRange(*spec.right_range, padding=0.02)

    def clear(self) -> None:
        self.buffer.clear()
        for item, _ in self.items:
            item.setData([], [])
        self.prune_markers(float("inf"))

    def add_marker(self, t: float, label: str) -> None:
        lines = []
        for i, p in enumerate(self.plots):
            ln = pg.InfiniteLine(pos=t, angle=90, movable=False,
                                 pen=pg.mkPen("#e0a000", width=1.5, style=QtCore.Qt.PenStyle.DashLine),
                                 label=label if i == 0 else None,
                                 labelOpts={"position": 0.92, "color": "#a06800", "fill": (255, 255, 255, 170),
                                            "anchors": [(0, 0.5), (0, 0.5)]})
            p.addItem(ln, ignoreBounds=True)
            lines.append(ln)
        self.markers.append((t, lines))

    def prune_markers(self, t_min: float) -> None:
        keep = []
        for t, lines in self.markers:
            if t < t_min:
                for p, ln in zip(self.plots, lines):
                    p.removeItem(ln)
            else:
                keep.append((t, lines))
        self.markers = keep

    def redraw(self, t_right: float, window: float) -> None:
        buf = self.buffer
        if buf.n == 0:
            return
        i0, i1 = buf.window(t_right - window)
        t = buf.t[i0:i1]
        for item, c in self.items:
            item.setData(*peak_decimate(t, buf.column(c.field)[i0:i1], MAX_POINTS))
        self.plots[0].setXRange(t_right - window, t_right, padding=0)
        if buf.t[0] > 0:
            self.prune_markers(buf.t[0])


class PlotPanel(QtWidgets.QWidget):
    """Both stacks; shows the one for the current data mode."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.normal = PlotStack(NORMAL_PLOTS, NORMAL_FIELDS, NORMAL_RATE_HZ)
        self.raw = PlotStack(RAW_PLOTS, RAW_FIELDS, RAW_RATE_HZ)
        self.stack = QtWidgets.QStackedWidget()
        self.stack.addWidget(self.normal)
        self.stack.addWidget(self.raw)
        lay = QtWidgets.QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.stack)
        self.window_s = 10.0
        self.paused = False
        self.mode = "normal"

    def set_window(self, seconds: float) -> None:
        """Antialiasing costs ~5x at long windows; use it only for the 10 s view."""
        self.window_s = seconds
        aa = seconds <= 10.0
        for stack in (self.normal, self.raw):
            for item, _ in stack.items:
                item.opts["antialias"] = aa
                item.curve.opts["antialias"] = aa

    def set_mode(self, mode: str) -> None:
        if mode != self.mode and mode in ("normal", "raw"):
            self.mode = mode
            self.stack.setCurrentWidget(self.raw if mode == "raw" else self.normal)

    def current(self) -> PlotStack:
        return self.raw if self.mode == "raw" else self.normal

    def add_samples(self, samples) -> None:
        normal = [s for s in samples if s.kind == "normal"]
        raw = [s for s in samples if s.kind == "raw"]
        self.normal.buffer.extend(normal)
        self.raw.buffer.extend(raw)
        if samples:
            self.set_mode(samples[-1].kind)

    def add_marker(self, t: float, label: str) -> None:
        self.normal.add_marker(t, label)
        self.raw.add_marker(t, label)

    def set_autoscale(self, on: bool) -> None:
        self.normal.set_autoscale(on)
        self.raw.set_autoscale(on)

    def clear(self) -> None:
        self.normal.clear()
        self.raw.clear()

    def redraw(self, t_now: float) -> None:
        if self.paused:
            return
        stack = self.current()
        last = stack.buffer.last_t
        t_right = max(t_now, last if last is not None else 0.0)
        stack.redraw(t_right, self.window_s)
