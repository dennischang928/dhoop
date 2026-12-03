"""Command line entry point: `dhoop-host` / `python -m dhoop_host`."""
from __future__ import annotations

import argparse
import sys


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="dhoop-host", description="Dhoop band desktop test host")
    src = p.add_argument_group("start with a source (GUI)")
    src.add_argument("--fake", action="store_true", help="connect to the simulated band")
    src.add_argument("--fake-raw", action="store_true", help="simulated band in raw (r:) mode")
    src.add_argument("--serial", nargs="?", const="auto", metavar="PORT",
                     help="connect over USB serial (default: auto-pick the Espressif port)")
    src.add_argument("--ble", nargs="?", const="", metavar="ADDRESS", help="connect over Bluetooth LE")
    src.add_argument("--fake-start", type=float, default=0.0, metavar="S",
                     help="start the simulated 120 s scenario S seconds in (50 = just before walking)")
    src.add_argument("--replay", metavar="FILE", help="replay a CSV or raw text recording")
    src.add_argument("--speed", choices=["1", "4", "max"], default="1", help="replay speed")
    gui = p.add_argument_group("GUI options")
    gui.add_argument("--log", action="store_true", help="start CSV logging right away")
    gui.add_argument("--log-dir", help="CSV folder (default host/logs/)")
    gui.add_argument("--mesh", help="housing OBJ (default ../iphone-app/Resources/housing.obj)")
    gui.add_argument("--no-3d", action="store_true", help="don't create the OpenGL view")
    gui.add_argument("--screenshot", metavar="PNG", help="save a window screenshot after a delay, then quit")
    gui.add_argument("--screenshot-delay", type=float, default=8.0, metavar="S")
    head = p.add_argument_group("headless checks (no display needed)")
    head.add_argument("--selftest", action="store_true", help="fake source -> logger -> verify CSV -> replay")
    head.add_argument("--selftest-seconds", type=float, default=3.0)
    head.add_argument("--serial-test", type=float, metavar="SECONDS",
                      help="record SECONDS of live data from the board over USB and verify it")
    head.add_argument("--port", help="serial port for --serial-test")
    head.add_argument("--out", help="output folder for the headless checks (default: a temp folder)")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.selftest:
        from .selftest import run_selftest

        return run_selftest(args.selftest_seconds, args.out)
    if args.serial_test is not None:
        from .selftest import run_serial_test

        return run_serial_test(args.serial_test, args.port, args.out)
    from .app import run_gui

    return run_gui(args)


if __name__ == "__main__":
    sys.exit(main())
