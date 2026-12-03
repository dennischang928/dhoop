"""Qt application setup and the scripted start options."""
from __future__ import annotations

import sys
from pathlib import Path


def run_gui(args) -> int:
    try:
        from PySide6 import QtCore, QtWidgets
        import pyqtgraph as pg
    except ImportError as exc:
        print(f"GUI dependencies missing ({exc}). Install with: pip install -e .", file=sys.stderr)
        return 1

    QtWidgets.QApplication.setAttribute(QtCore.Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
    app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv[:1])
    app.setApplicationName("Dhoop host")
    app.setStyle("Fusion")
    pal = app.palette()
    pg.setConfigOptions(antialias=True, background=pal.color(pal.ColorRole.Base),
                        foreground=pal.color(pal.ColorRole.Text))

    from .ui.mainwindow import MainWindow

    win = MainWindow(args)
    win.show()

    def pick(key):
        win.source_combo.setCurrentIndex(win.source_combo.findData(key))

    start = None
    if args.replay:
        if win.load_replay(args.replay):
            idx = {"1": 0, "4": 1, "max": 2}[args.speed]
            win.speed_combo.setCurrentIndex(idx)
            start = "replay"
    elif args.fake or args.fake_raw:
        start = "fake-raw" if args.fake_raw else "fake"
    elif args.serial:
        start = "serial"
        if args.serial != "auto":
            win.port_combo.addItem(args.serial, args.serial)
            win.port_combo.setCurrentIndex(win.port_combo.count() - 1)
    elif args.ble is not None:
        start = "ble"
        if args.ble:
            win.ble_combo.addItem(args.ble, args.ble)
            win.ble_combo.setCurrentIndex(win.ble_combo.count() - 1)
    if start:
        pick(start)
        win.connect_source()
    if args.log:
        win.log_btn.setChecked(True)

    if args.screenshot:
        out = Path(args.screenshot)
        out.parent.mkdir(parents=True, exist_ok=True)
        delay_ms = int(args.screenshot_delay * 1000)
        if not args.replay:  # a couple of markers so the screenshot shows them
            QtCore.QTimer.singleShot(int(delay_ms * 0.35), lambda: win.mark("finger on"))
            QtCore.QTimer.singleShot(int(delay_ms * 0.7), lambda: win.mark("watch_bpm=66"))

        def shoot():
            ok = win.save_screenshot(out)
            gl = "rendering" if win.view3d.is_rendering() else f"NOT rendering ({win.view3d.message})"
            print(f"screenshot {'saved' if ok else 'FAILED'}: {out}; 3D view {gl}")
            win.close()
            app.quit()

        QtCore.QTimer.singleShot(delay_ms, shoot)

    return app.exec()
