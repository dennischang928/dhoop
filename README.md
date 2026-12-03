# Dhoop

A wrist band for the GE 1111 team project. A Seeed XIAO ESP32S3 reads a MAX30102
(heart rate) and an MPU6500 IMU (orientation, steps) and streams the data over USB
and Bluetooth to an iPhone/Mac app and a desktop test tool.

| Folder | What it is | Start here |
|--------|------------|------------|
| `firmware/` | ESP-IDF firmware (PlatformIO): heart rate, orientation, steps, BLE | [firmware/README.md](firmware/README.md) |
| `iphone-app/` | Dhoop SwiftUI app (iPhone + Mac): live view, trends, calories, 3D housing | [iphone-app/README.md](iphone-app/README.md) |
| `host/` | Python test bench (macOS + Windows): live plots, CSV logging, replay | [host/README.md](host/README.md) |
| `Dhoop.f3z` | Fusion 360 archive of the band design (open in Fusion: File → Open → Open from my computer) | |

## Quick start
```bash
cd firmware && pio run -t upload          # flash the band (USB)
cd host && uv run dhoop-host --serial     # live plots + logging on a computer
open iphone-app/Dhoop.xcodeproj           # build the app in Xcode
```

## Course context
GE 1111, Fall 2026, 4 credits, status: Taking (per `Academics/agents.md`).

## Source of truth
Requirements: `project-brief.md` (kept locally with the team contract, gitignored).
Behaviour of each part: its folder's README.
The band's data format is defined in `firmware/README.md`.

## Current state (2026-12-02)
- Firmware flashed and running. Resting heart rate on the wrist matched an
  Apple Watch. Heart rate while moving keeps updating but isn't validated.
- Host tool passed its live USB test (25 lines/s, no loss).
- Mac app connects to the band over Bluetooth and shows live data.
- Not yet installed on the iPhone. How the IMU sits in the housing is set by
  observation (app default "chip up · 180°"), not measured.

## Update rules
Each subfolder keeps its own README current. Team paperwork (`Dhoop/`,
`project-brief.md`, `teamcontract*.typ`) stays local and gitignored. Don't commit build output
(`.pio/`, Xcode DerivedData, `host/.venv/`, `host/logs/`). Agents: read
[AGENTS.md](AGENTS.md) first.

## Open items (unresolved)
- The brief names a Raspberry Pi Pico and MATLAB; whether this ESP32 build meets
  that requirement hasn't been confirmed.
