# Dhoop firmware: XIAO ESP32S3 (ESP-IDF + PlatformIO)

Reads the GY-521 IMU and the GY-MAX30102 over I2C and streams yaw/pitch/roll and
heart rate over USB serial (115200) and Bluetooth LE (device name **Dhoop**), in a
serial-plotter format. Heart rate works on the fingertip and on the wrist.

## Sensors and addresses

| Module      | Chip                            | I2C address | ID register      |
|-------------|---------------------------------|-------------|------------------|
| GY-521      | MPU6500 (MPU6050-compatible)    | **0x68**    | 0x75 → 0x70      |
| GY-MAX30102 | MAX30102                        | **0x57**    | 0xFF → 0x15      |

The addresses are fixed in `src/main.c` (`IMU_ADDR`, `MAX30102_ADDR`).

## Wiring

| Signal | XIAO pin | GPIO | GY-521 | GY-MAX30102 |
|--------|----------|------|--------|-------------|
| 3V3    | 3V3      | –    | VCC    | VIN         |
| GND    | GND      | –    | GND    | GND         |
| SDA    | D4       | 5    | SDA    | SDA         |
| SCL    | D5       | 6    | SCL    | SCL         |
| –      | –        | –    | AD0 → GND (keeps 0x68) | – |

Onboard LED (GPIO21, active LOW) lights while a heart rate is locked.
I2C runs at 100 kHz with internal pull-ups on.

## Source files

| File | What it does |
|------|--------------|
| `src/main.c` | Sensor setup, 100 Hz loop, orientation filter, IR LED auto-gain, motion gate, output |
| `src/heart.c` | Heart-rate algorithm (pure C, no ESP-IDF; also compiles on a computer) |
| `src/activity.c` | Step counter + activity classifier (pure C, testable on a computer) |
| `src/ble.c` | BLE peripheral: UART service, Heart Rate service, link-stability settings |
| `tools/plot.py` | Live plot over USB or BLE |
| `tools/hr_sim.c` | Simulated fingertip/wrist/no-pulse signals: new vs old algorithm |
| `tools/act_sim.c` | Simulated sitting, typing, gestures, walking, running for the step counter |
| `tools/record_raw.py` + `tools/hr_replay.c` | Record real raw IR (debug build) and replay it through both algorithms |

## Serial output

One line every 40 ms (25 Hz):

```
yaw:12.3,pitch:-4.5,roll:1.2,bpm:58,pulse:31.4,ir_k:127.7,q:85,mot:0,steps:1234,act:2,spm:108
```

| Field | Meaning |
|-------|---------|
| `yaw`, `pitch`, `roll` | degrees; pitch/roll use a complementary filter (gyro + accel) |
| `bpm`   | heart rate; 0 = no reliable reading yet |
| `pulse` | filtered pulse waveform, scaled to about ±50 |
| `ir_k`  | raw IR / 1000; sensor is touching skin above ~20 |
| `q`     | heart-signal quality 0–100; readings below 35 are not used |
| `mot`   | 1 while the IMU sees movement (heart-rate updates paused) |
| `steps` | steps since power-on |
| `act`   | activity: 0 still, 1 moving (not stepping), 2 walking, 3 running |
| `spm`   | cadence in steps per minute; 0 when not walking/running |

Notes:
- **Keep the board still for the first ~5 s after reset**: it calibrates gyro bias then.
  Opening the USB serial port resets the board.
- **Yaw** is gyro-only (no magnetometer). Drift control:
  - boot calibration is accepted only if the board was still; otherwise the last good
    gyro bias saved in flash (NVS) is used;
  - while the board is still (1 s of < 2 °/s and steady 1 g), yaw stops integrating
    and the bias is re-learned, so a resting wrist doesn't drift (measured: 0.0° over 54 s);
  - heading uses all three gyro axes (tilt-corrected), so a raised wrist turns correctly.
  Yaw can still drift a few degrees per minute while you move; zero it from the app,
  or add a magnetometer (QMC5883L/BMM150, or an MPU9250) for true heading.
  This chip's gyro offset is about 3.3 / −2.6 / 0.8 °/s.
- **Heart rate** appears about 8–13 s after skin contact and updates every second.

This `name:value,...` format works with the Arduino IDE 2 Serial Plotter,
SerialPlot, Better Serial Plotter and similar tools.

## How heart rate works (and why it now works on the wrist)

A wrist pulse is about 10× weaker than a fingertip's (measured here: 150 counts
peak-to-peak, ~0.12 % of the IR level) and is easily swamped by breathing,
pressure changes and movement. The firmware therefore:

1. **Auto-gains the IR LED** (0.8–51 mA) to keep the reading near half of full scale.
2. **Band-passes 0.6–4 Hz** (36–240 BPM) with a 4th-order high-pass that removes
   breathing drift.
3. **Uses autocorrelation over a 6 s window** (all beats at once) instead of
   picking single peaks, updated every second, with a median of the last 5.
4. **Checks the signal repeats over two beats** and reports `q`; weak or
   non-periodic windows are ignored, so noise doesn't produce fake numbers.
5. **Pauses updates while the IMU sees movement**, holding the last value for up to 8 s.

Measured on a wrist (81 s recording, `tools/hr_replay.c`): new algorithm gave a
reading 89 % of the time, 54.2 ± 4.3 BPM, matching the signal's spectral peak
(54 BPM); the previous peak-picker jumped between 70 and 194 BPM. Live on the
wrist afterwards it read 56–61 BPM (q 80–88), which matched an Apple Watch worn on
the other wrist (checked 2026-12-01).

Wearing tips: sensor flat against the back of the wrist just above the wrist
bone, strap snug but not tight, and shield it from outside light (a black foam
or tape ring around the sensor). The MAX30102 has only red/IR LEDs; watches use
green, which tolerates motion better (MAX30101 adds green).

## Steps and activity

`src/activity.c` uses the accelerometer magnitude (gravity removed, 3 Hz
low-pass), which bumps once per footstep:

- A bump only counts as part of a **rhythm**. The first 5 regular steps are held
  back and added together once the rhythm is confirmed, so waving, typing or
  reaching doesn't add steps. A pause over 2 s or a badly broken rhythm restarts it.
- Bumps far too early for the current rhythm are ripples of the same step.
- If the rhythm is slower than 70 steps/min with bumps in between, it was locked
  onto arm swings (one per two steps) and switches to the real step rhythm.
- **Activity**: walking/running when a rhythm is active (running at 140+ steps/min),
  still when there's almost no movement, otherwise moving. A new state must last 1.5 s.

Simulation (`tools/act_sim.c`): no false steps sitting, typing or gesturing;
walking/brisk walking/running counted within ±1 step per minute. A very gentle
slow walk where arm swing outweighs the footstep still counts about half (open item).
The count restarts at 0 when the board restarts; the app keeps a session total.

## Bluetooth (BLE)

The board advertises as **Dhoop** and sends the same lines over BLE:

| Service | UUID | What it does |
|---------|------|--------------|
| Nordic UART (NUS) | `6E400001-B5A3-F393-E0A9-E50E24DCCA9E` | TX `…0003` notifies the text lines; write `z` to RX `…0002` to zero yaw |
| Heart Rate | `0x180D` | standard BPM notifications (1 Hz) for fitness apps |

One device can connect at a time. The iPhone app lives in `../iphone-app`.

Link stability: TX power +18 dBm (default ≈ +9), connection interval 30–50 ms and
a 6 s supervision timeout (default ≈ 2 s) so brief blockage doesn't drop the link;
the app auto-reconnects. **Clip on the XIAO's antenna**: it matters more than any
setting. On the wrist, the body itself blocks 2.4 GHz, so keep the phone on the
same side when you can.

## Live plot on the Mac (no extra apps needed)

Over USB (close any serial monitor first; only one program can hold the port):

```bash
uv run --with pyserial --with matplotlib tools/plot.py
```

Over BLE (run from Terminal so macOS can ask for Bluetooth permission):

```bash
uv run --with bleak --with matplotlib tools/plot.py --ble
```

## Build / flash / monitor

```bash
pio run                 # build
pio device list         # find the port (/dev/cu.usbmodem*)
pio run -t upload       # flash
pio device monitor      # raw text output (Ctrl+C to quit)
```

If `pio` isn't on your PATH, use `~/.platformio/penv/bin/pio`.

If upload can't connect or the board goes silent: hold **BOOT**, tap **RESET**,
release **BOOT**, flash again, then tap **RESET** once to run the firmware.

## Testing the heart-rate algorithm

```bash
cc -O2 -o /tmp/hr_sim tools/hr_sim.c -lm && /tmp/hr_sim          # simulated signals
pio run -e raw -t upload                                           # raw-IR debug build
~/.platformio/penv/bin/python tools/record_raw.py wrist.txt 80     # record real data
cc -O2 -o /tmp/hr_replay tools/hr_replay.c -lm && /tmp/hr_replay wrist.txt
pio run -e seeed_xiao_esp32s3 -t upload                            # back to normal firmware
```

## Troubleshooting

- **A sensor fails at boot** (`not responding at 0x..`): check 3V3/GND and SDA/SCL.
- **MAX30102 unreliable:** many GY-MAX30102 boards pull SDA/SCL up to 1.8 V. Move
  the pull-up jumper to 3.3 V or add 4.7 kΩ pull-ups to 3V3.
- **`bpm` stays 0:** check `ir_k` is above 20 (touching skin) and `q`. Low `q`
  means a weak signal: tighten the strap, block outside light, keep still.
