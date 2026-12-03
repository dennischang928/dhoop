# Dhoop host: desktop test bench for the band

## Purpose
A cross-platform (macOS + Windows) Python GUI for bench-testing the Dhoop band:
connect over **USB serial or BLE**, plot every field live, rotate a 3D model of the
housing from yaw/pitch/roll, log to CSV with event markers, and replay recordings.

## Scope
Belongs here: the host tool's code (`dhoop_host/`), its tests, and its packaging.
Does not belong here: firmware (`../firmware/`), the phone app (`../iphone-app/`),
the housing mesh (`../iphone-app/Resources/housing.obj`, read by this tool, never written). Recorded logs go to `logs/`,
which is generated data and gitignored.

## Run it

Needs Python 3.10+.

**With uv (macOS or Windows)**, from this folder:
```bash
uv run dhoop-host                 # GUI; pick a source and press Connect
uv run dhoop-host --fake          # simulated band (no hardware)
uv run dhoop-host --serial        # USB, auto-picks the Espressif port (303A:1001)
uv run dhoop-host --ble           # BLE, first device named "Dhoop"
uv run dhoop-host --replay FILE   # replay a CSV or raw text log (--speed 1|4|max)
uv run dhoop-host --selftest      # headless check, no display needed
uv run dhoop-host --serial-test 10   # headless check against the real board over USB
uv run pytest                     # unit tests
```
uv creates `.venv/` here (~400 MB, mostly Qt). This folder is under `My_Drive`; if
that folder is synced, put the environment elsewhere with
`UV_PROJECT_ENVIRONMENT=~/.venvs/dhoop-host` (macOS) /
`set UV_PROJECT_ENVIRONMENT=%USERPROFILE%\.venvs\dhoop-host` (Windows).

**On Windows, just double-click `Dhoop Host.bat`.** The first run creates the
Python environment in `%USERPROFILE%\.venvs\dhoop-host` (needs Python 3.10+ from
python.org and internet; a few minutes), later runs open the window straight away.
It uses uv if installed. Options pass through (`"Dhoop Host.bat" --fake`); add
`--reinstall` after updating the code.

**Without uv:**
```bash
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e .                   # plus: pip install pytest   (for the tests)
python -m dhoop_host --fake        # same options as dhoop-host
```

Platform notes
- **macOS**: the port is `/dev/cu.usbmodem*`. For BLE, start it from Terminal (or
  another app that has Bluetooth permission) so macOS can ask for access.
- **Windows**: the port is `COMx` (auto-picked by USB ID). BLE uses bleak's WinRT
  backend in its own thread; Bluetooth must be on in Settings.
- Only one program can hold the serial port, and the band accepts **one BLE central**
  at a time: close the Arduino monitor / `tools/plot.py` / the iPhone app first.
- **Opening the USB port resets the board**: keep it still for ~5 s (gyro calibration);
  data starts ~5 s after Connect.

## Features
| Area | What it does |
|------|--------------|
| Connection | Serial port list (Espressif first, auto-pick), BLE scan for `Dhoop`, connect/disconnect, auto-reconnect, status: lines/s, last-line age, data / log / malformed counts, estimated lost lines, HRS BPM (BLE 0x2A37) |
| Plots | Normal firmware: pulse + IR, BPM + quality, yaw/pitch/roll, steps + cadence, activity + motion gate. Raw firmware (`r:` lines, auto-detected): raw IR, accel, LED/moving/cadence. Window 10 s / 60 s / 5 min, pause (P), autoscale; mouse zoom/pan |
| 3D housing | `../iphone-app/Resources/housing.obj` (40k triangles) rotated by R = Rz(yaw)·Ry(pitch)·Rx(roll) with a mount offset (0/90/180/270° about X, Y, Z; default X 90 so the thin Y axis points up), "Set as neutral", "Zero yaw" (BLE write `z`). IMU axes drawn red/green/blue. In raw mode it tilts from the accelerometer. Falls back to a message if OpenGL is missing (`--no-3d` forces it) |
| CSV logging | Start/Stop, timestamped file in a chosen folder (default `host/logs/`), every row flushed, fsync about once a second; optional `_raw.txt` with every received line (ESP-IDF logs too) |
| Event markers | Space = "mark", keys 1-8 = editable presets ("start walking", "stop", "finger on", ...), custom label, **Watch BPM reference** (`watch_bpm=72`, shown as watch vs band in stats), lab-test checklist whose ticks are logged. Markers appear as dashed lines on every plot |
| Replay | This tool's CSV, the iPhone app's Record CSV, any CSV with a time column, or raw text logs (`tools/record_raw.py`, `pio device monitor`, `_raw.txt`); 1×/4×/max, pause; events in the file are shown |
| Simulated band | 120 s scenario: off skin → sitting (BPM locks after ~10 s) → walking → running → resting, plus boot text, ESP-IDF log lines and an occasional cut-off line. `--fake-raw` for raw mode, `--fake-start S` to start mid-scenario |
| Session stats | BPM min/avg/max (q ≥ 35 only), % time with a valid BPM, % on skin, session steps (survives board resets), average cadence, activity split, line rate |
| Extras | Console with filter / show-data / hold, Save PNG (Ctrl/Cmd+S), settings remembered (QSettings) |

## CSV format
One header, fixed columns, both firmware modes in the same file:
```
host_time_iso,host_time_s,source,yaw,pitch,roll,bpm,pulse,ir_k,q,mot,steps,act,spm,ir,moving,led,ax,ay,az,cadence,event,extra
2026-12-02T17:37:12.884Z,0.041,serial,-0.6,-13.4,38.2,65,-8.9,123.0,84,0,0,1,0,,,,,,,,,
2026-12-02T17:37:15.120Z,2.277,host,,,,,,,,,,,,,,,,,,,,finger on,
```
- `host_time_iso`: UTC, ISO-8601 with milliseconds, when the line arrived.
- `host_time_s`: monotonic seconds since logging started.
- `source`: `serial`, `BLE`, `fake`, `fake-raw`, `replay`, or `host` (marker rows).
- Data values are written exactly as the board printed them; the other mode's columns
  are empty. Marker rows have only `event` filled.
- `extra`: any unknown `name:value` fields a future firmware adds (`name=value;...`).
- ESP-IDF log lines and boot text are never written as data (they go to `_raw.txt`).

## Contents map
| Path | What it is |
|------|------------|
| `pyproject.toml` | Package + dependencies (PySide6-Essentials, pyqtgraph, PyOpenGL, numpy, pyserial, bleak); `dhoop-host` entry point |
| `dhoop_host/protocol.py` | Line parser (normal / raw / log / text / malformed), `LineAssembler` (newline reassembly), BLE UUIDs, HRS parser |
| `dhoop_host/hub.py` | `DataHub`: thread-safe meeting point of sources, logger, stats and GUI |
| `dhoop_host/logger.py` | `CsvLogger` (columns, flushing, raw text) |
| `dhoop_host/stats.py` | Session statistics |
| `dhoop_host/buffers.py` | Ring buffer for plotting |
| `dhoop_host/mesh.py` | Tiny OBJ loader, rotation math (housing ↔ IMU ↔ world) |
| `dhoop_host/sources/` | `serial_src.py` (reader thread), `ble_src.py` (bleak in its own asyncio thread), `replay.py`, `fake.py` |
| `dhoop_host/ui/` | `mainwindow.py`, `plots.py` (pyqtgraph), `view3d.py` (pyqtgraph.opengl) |
| `dhoop_host/selftest.py` | `--selftest` and `--serial-test` headless checks |
| `dhoop_host/cli.py`, `app.py` | Command line and Qt start-up (incl. `--screenshot PNG` for scripted screenshots) |
| `tests/` | pytest: parser, reassembly, logger, hub, stats, replay formats, fake source, serial reader on a pty, BLE against a mocked bleak, mesh/rotation, GUI smoke test (offscreen) |
| `logs/` | Default log folder (created on first use; gitignored) |

## Design notes
- Data never waits on the GUI: serial is read in a thread, BLE runs bleak in its own
  asyncio loop thread (no qasync needed, and it sidesteps the Windows STA/COM issue
  with GUI threads). Parsing and CSV writes happen in those threads; the GUI drains
  new samples on a 30 fps timer.
- Long plot windows are min/max decimated to ~1200 points per curve; antialiasing is
  used only for the 10 s window.
- "Est. lost" compares the time span of a connection with the number of lines received
  (25 or 100 per second), tolerating one line of timing jitter.

## Current state
Active, created 2026-12-02. Verified on macOS: pytest suite, `--selftest`, GUI with the
simulated band (normal and raw), replay, OpenGL 3D view rendering.
See "Open items" for what was not verified.

## Update rules
- If the firmware's line format changes, update `protocol.py` (`NORMAL_FIELDS`,
  `RAW_FIELDS`), the fake band, and the tests together. The CSV column order is fixed
  by `logger.COLUMNS`; add new columns at the end only.
- Keep this tool read-only towards `../iphone-app/` and `../firmware/`.
- Run `uv run pytest` and `uv run dhoop-host --selftest` after changes.

## Open items (unresolved)
- BLE was tested only against a mocked bleak (the agent's shell can't use Bluetooth on
  macOS); a live BLE session with the band has not been run.
- Windows has not been run.
- The live USB test (`--serial-test 10`) has not been run against the board yet: on
  2026-12-02 it wasn't showing up as a USB device. The serial reader was tested on a
  pseudo-terminal.
- The IMU-to-housing axis mapping is not measured; the default mount offset (X 90°)
  is a guess based on Y being the housing's thin axis.
