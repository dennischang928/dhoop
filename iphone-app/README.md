# Dhoop app (iPhone + Mac)

## Purpose
SwiftUI app for the Dhoop band (XIAO ESP32S3). It connects over Bluetooth LE, shows
heart rate, steps, calories and a live 3D model of the housing, keeps a per-minute
history with Day / Week / Month trends, and can record every reading to CSV.

## Scope
App source, its XcodeGen spec, bundled resources and the icon script. The firmware
lives in `../firmware`, the Python host tool in `../host`, the CAD in `../cad`.

## Contents map
| Path | What it is |
|------|------------|
| `project.yml` | XcodeGen spec: `Dhoop` (iOS 17+) and `DhoopMac` (macOS 14+), same sources |
| `Dhoop.xcodeproj` | Generated from `project.yml`; don't edit by hand |
| `Sources/DhoopApp.swift` | App entry: SwiftData container, defaults |
| `Sources/ContentView.swift` | Tabs (Now, Trends, Settings), first-launch setup, Demo switch, recordings list |
| `Sources/SensorLink.swift` | CoreBluetooth central: find, connect, auto-reconnect, parse lines, Demo feed hook |
| `Sources/Recorder.swift` | Raw CSV recording to Documents |
| `Sources/History.swift` | SwiftData `MinuteRecord`, live per-minute aggregation, background store, trend reports, CSV export |
| `Sources/Calories.swift` | Every formula: BMR, Keytel, METs, HR zones, resting HR, signal trust |
| `Sources/Profile.swift` | Settings keys, defaults, body profile |
| `Sources/Demo.swift` | Fake live band and five weeks of made-up history |
| `Sources/Housing.swift` | SceneKit housing model and the orientation math |
| `Sources/NowView.swift` | Live tab: heart card, today ring, activity, record, motion, Motion detail |
| `Sources/TrendsView.swift` | Trends tab: summary cards, charts, detail pages |
| `Sources/Onboarding.swift` | Setup flow and the profile form |
| `Sources/WearGuide.swift` | Drawn "how to wear it" pictures |
| `Sources/PairView.swift` | Searching → found → connected screen |
| `Sources/SettingsView.swift` | Settings and the picture-first help page |
| `Sources/Components.swift` | Cards, progress dots, status pill, band glyph, colours |
| `Sources/Assets.xcassets` | App icon and orange accent colour |
| `Resources/` | `housing.obj` for the 3D view (see its README) |
| `Support/` | Info.plists and the Mac entitlements |
| `tools/make_icon.py` | Redraws the app icon: `uv run --with pillow tools/make_icon.py` |

## Screens
- **Setup** (first launch, skippable, rerun from Settings): welcome, name your band,
  weight / height / age / sex with kg or lb, how to wear it, pair, done.
  The name shows across the app; the band still advertises as `Dhoop`.
- **Now**: status pill, heart rate with a signal ring (full orange means trust the
  number; a dim number means a rough reading while moving), coaching pictures when the
  signal is bad, today's step ring against the goal, calories (total and active, plus
  where the active number came from), active minutes, resting HR, activity, Record,
  and the 3D band. A haptic plays when a reading locks.
- **Motion** (tap the 3D band): big model, Set as neutral, Zero yaw, chip-mount picker,
  10 s angle graph.
- **Trends**: Day (hourly bars), Week (last 7 days), Month (last 30 days). Cards for
  heart rate (range band, average, resting line), steps (goal line), calories (resting
  and active stacked), active minutes and HR zones. Tap a card for the full chart; tap
  a bar for its value.
- **Settings**: name, profile, step goal, chip mount, recordings, history export,
  Demo mode, help, rerun setup.

## Board data
The firmware sends lines like
`yaw:12.3,pitch:-4.5,roll:1.2,bpm:72,pulse:31.4,ir_k:118.2,q:64,mot:0,steps:1234,act:2,spm:108`
at 25 Hz on the Nordic UART TX characteristic; writing `z` to RX zeros yaw. Missing
keys count as 0 and unknown keys are ignored. `ir_k > 20` means the sensor touches skin.
A heart-rate sample is trusted only when `bpm > 0`, on skin, and `q >= 35` at rest or
`q >= 25` while moving.

## History
The 25 Hz stream isn't stored. Each minute becomes one SwiftData row: seconds of data,
seconds worn, trusted-pulse count, average / min / max BPM (trusted samples only), new
steps, seconds still / moving / walking / running, cadence and active kcal. A month of
all-day wear is about 25,000 rows. All reads and writes run on a background
`ModelActor`.

Steps: the board counts from power-on. History adds only the increase since the last
count it saw (saved across launches, so reconnecting doesn't double count). A smaller
count means the board restarted, so the whole new count is added. The session total on
the Now tab is unchanged: it keeps counting through board restarts and resets with its
button.

## Calories (`Sources/Calories.swift`)
- Resting: Mifflin–St Jeor, 10 W + 6.25 H − 5 A + 5 (men) or − 161 (women); "Other"
  uses − 78. Spread over the day.
- Active, from heart rate: Keytel et al. (2005), used when a minute has at least 10 s
  of trusted pulse and 20 s of movement. Men (−55.0969 + 0.6309 HR + 0.1988 W +
  0.2017 A) / 4.184, women (−20.4022 + 0.4472 HR − 0.1263 W + 0.074 A) / 4.184 kcal/min,
  minus resting.
- Active, otherwise: METs from the band's activity (moving 2.0, walking 2.8–5.0 by
  cadence, running 8.3–9.8), (MET − 1) × 3.5 × W / 200 kcal/min.
- Zones: max HR = 208 − 0.7 × age (Tanaka); zones at 50/60/70/80/90 %.
- Resting HR: mean of the lowest 10 % of still minutes with a good pulse (at least 5).

Each minute keeps the calories worked out with the profile at that time; editing the
profile changes new minutes only.

## 3D model and calibration
`Resources/housing.obj` (mm, Y is the thin axis) renders in SceneKit with an orange
material, two soft lights and strap stubs on the ±Z ends. The board's angles become a
rotation R = Rz(yaw)·Ry(pitch)·Rx(roll) (the firmware's Z-Y-X order). The model shows
`rest · B · R0⁻¹ · R · B⁻¹`:
- `rest` is a fixed view: top face toward you, turned 90° clockwise for the
  checking-the-time pose.
- B is the chip mount picked in Motion or Settings (chip up or down, 0/90/180/270°).
  The default (chip up, 0°) is a guess.
- R0 is the neutral pose. **Set as neutral** saves the current pitch and roll and sends
  Zero yaw, so the band's pose right then shows as `rest`. **Zero yaw** alone resets
  heading.

## Demo mode
Settings → Demo mode (on by default in the Simulator, which has no Bluetooth). A fake
band sends real-format lines through the same parser 25 times a second, cycling
through walking, still, moving and running. The first time Demo turns on it also writes
five weeks of made-up minutes (tagged `isDemo`). Demo rows are hidden while Demo is off;
**Clear demo data** deletes them. A DEMO badge shows while it's on.

## Run it on your iPhone
1. Open `Dhoop.xcodeproj` in Xcode.
2. Select the **Dhoop** target → *Signing & Capabilities* → pick your **Team**.
   If the bundle ID is taken, change it to something unique, such as
   `edu.neu.ge1111.dhoop.yourname`.
3. Plug in the iPhone, choose it as the run destination, press **Run** (⌘R).
4. First time only, on the phone: turn on Developer Mode (Settings → Privacy &
   Security) and trust your certificate (Settings → General → VPN & Device Management).
5. Allow Bluetooth when asked, then follow the setup.

With a free Apple ID the app stops opening after 7 days; press Run again.

On the Mac, choose the **DhoopMac** scheme and press Run.

## Recordings
Tap the red button on the Now tab. Each recording is one CSV in the app's Documents
folder, named like `Dhoop-2026-12-01_14-30-05.csv`:

```
time_s,timestamp,yaw,pitch,roll,bpm,pulse,ir_k,q,mot,steps,act,spm
0.012,2026-12-01T19:30:05.123Z,12.3,-4.5,1.2,72.0,31.4,118.2,64,0,1234,2,108
```

`steps` is the session count. If the band drops out, the same file continues after it
reconnects (look for a gap in `time_s`). Find files under the folder button or
Settings → Recordings, and in the Files app under Dhoop. The Mac app keeps them in
`~/Library/Containers/edu.neu.ge1111.dhoop.mac/Data/Documents`.

Settings → Export history writes every stored minute to one CSV
(`minute_start, seconds, worn_s, hr_avg, hr_min, hr_max, hr_samples, steps, still_s,
moving_s, walking_s, running_s, cadence, active_kcal, kcal_source, demo`).

## Screenshot launch arguments
For the Simulator only; each lasts one launch:
`-hasOnboarded YES`, `-onboardingStep 0…5`, `-startTab now|trends|settings`,
`-trendRange day|week|month`, `-trendDetail heart|steps|calories|active|zones`,
`-openMotion YES`, `-openHelp YES`, `-scrollTo motion|zones|help`, `-demoMode NO`.

## Current state
Active. Redesigned 2026-12-02 (setup flow, history, trends, calories, 3D model, Demo).
All three builds pass (Simulator, Mac, signed device). Checked in the iPhone 17 Pro
Simulator with Demo data only.

## Update rules
- After adding files or changing settings in `project.yml`, run
  `/opt/homebrew/bin/xcodegen generate`. Never put a `DEVELOPMENT_TEAM` in `project.yml`.
- Put new health formulas in `Sources/Calories.swift`, with their source.
- Changing `MinuteRecord` fields changes the SwiftData schema; old stores fall back to
  memory if they can't open, so add a migration if real data matters by then.
- Keep this README's contents map in step with `Sources/`.

## Open items (unresolved)
- How the IMU sits in the housing hasn't been measured; the default mount is a guess.
  Tilt the real band and pick the matching option, then write it down here.
- Which housing face (+Y or −Y) sits on the wrist is unknown, so the 3D view may show
  the wrong face up.
- Not yet tried with the real band: reconnect after the redesign, calorie totals,
  coaching thresholds, and the haptic on lock.
- The Mac app built but wasn't opened.
