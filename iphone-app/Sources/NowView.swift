import Charts
import SwiftUI

/// Live tab: heart rate, today's totals, activity, recording and the 3D band.
struct NowView: View {
    let link: SensorLink
    let history: History
    @AppStorage(Key.bandName) private var bandName = "Dhoop"
    // `-openMotion YES` / `-scrollTo motion` on the command line (for screenshots).
    @State private var showMotion = UserDefaults.standard.bool(forKey: "openMotion")
    private let scrollTarget = UserDefaults.standard.string(forKey: "scrollTo")

    private var live: Bool { link.state == .connected || link.state == .reconnecting }

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
            ScrollView {
                if live {
                    VStack(spacing: 14) {
                        StatusPill(link: link)
                        if link.state == .reconnecting { reconnecting }
                        HeartCard(sample: link.latest, history: link.history)
                        TodayCard(link: link, history: history)
                        HStack(alignment: .top, spacing: 14) {
                            ActivityCard(sample: link.latest)
                            RecordCard(recorder: link.recorder)
                        }
                        .fixedSize(horizontal: false, vertical: true)
                        MotionCard(link: link) { showMotion = true }
                            .id("motion")
                    }
                    .padding(16)
                    .frame(maxWidth: 640)
                    .frame(maxWidth: .infinity)
                } else {
                    PairView(link: link, compact: true)
                        .padding(24)
                        .frame(maxWidth: .infinity)
                }
            }
            .task {
                guard let scrollTarget else { return }
                try? await Task.sleep(for: .seconds(1))
                proxy.scrollTo(scrollTarget, anchor: .bottom)
            }
            }
            .background(Color.pageBackground)
            .navigationTitle(bandName)
            .navigationDestination(isPresented: $showMotion) {
                MotionView(link: link)
            }
            .toolbar {
                if live && !link.isDemo {
                    ToolbarItem(placement: .primaryAction) {
                        Menu("Band", systemImage: "ellipsis.circle") {
                            Button("Disconnect", systemImage: "xmark.circle", role: .destructive) { link.disconnect() }
                        }
                    }
                }
            }
        }
    }

    private var reconnecting: some View {
        Card {
            HStack(spacing: 12) {
                ProgressView()
                VStack(alignment: .leading, spacing: 2) {
                    Text("Reconnecting").font(.headline)
                    Text("Out of range or restarting").font(.caption).foregroundStyle(.secondary)
                }
                Spacer()
                Image(systemName: "antenna.radiowaves.left.and.right")
                    .foregroundStyle(.orange)
                    .symbolEffect(.variableColor.iterative)
            }
        }
    }
}

// MARK: - Heart

/// What's wrong with the pulse signal, if anything, and how to fix it.
enum Coaching {
    case offSkin, holdStill, tighten, finding

    init?(_ s: Sample) {
        if !s.onSkin { self = .offSkin; return }
        if s.bpm == 0 && s.moving { self = .holdStill; return }
        if s.quality < 35 && !s.moving { self = .tighten; return }
        if s.bpm == 0 { self = .finding; return }
        return nil
    }

    var title: String {
        switch self {
        case .offSkin: "Put the sensor on skin"
        case .holdStill: "Hold still"
        case .tighten: "Tighten, or slide it up"
        case .finding: "Finding your pulse"
        }
    }
}

struct HeartCard: View {
    let sample: Sample
    let history: [Sample]
    @AppStorage(Key.age) private var age = 20

    private var trusted: Bool {
        Energy.trusted(bpm: sample.bpm, quality: sample.quality, moving: sample.moving, onSkin: sample.onSkin)
    }

    var body: some View {
        Card {
            VStack(alignment: .leading, spacing: 12) {
                CardHeader(title: "Heart rate", symbol: "heart.fill")
                HStack(alignment: .center) {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack(alignment: .firstTextBaseline, spacing: 6) {
                            Image(systemName: "heart.fill")
                                .font(.title)
                                .foregroundStyle(.orange)
                                .symbolEffect(.pulse, isActive: sample.bpm > 0)
                            Text(sample.bpm > 0 ? "\(Int(sample.bpm.rounded()))" : "--")
                                .font(.system(size: 60, weight: .bold, design: .rounded))
                                .monospacedDigit()
                                .contentTransition(.numericText(value: sample.bpm))
                                .opacity(trusted || sample.bpm == 0 ? 1 : 0.45)
                            Text("BPM").font(.headline).foregroundStyle(.secondary)
                        }
                        if sample.bpm > 0, let zone = Energy.zone(hr: sample.bpm, age: age), trusted {
                            Text("Zone \(zone)")
                                .font(.caption.weight(.bold))
                                .padding(.horizontal, 8)
                                .padding(.vertical, 3)
                                .foregroundStyle(zone >= 3 ? Color.black : .primary)
                                .background(zoneColor(zone), in: .capsule)
                        }
                    }
                    Spacer(minLength: 0)
                    ConfidenceRing(quality: sample.quality, moving: sample.moving, onSkin: sample.onSkin)
                }
                if let coach = Coaching(sample) {
                    CoachBanner(coach: coach)
                        .transition(.opacity)
                } else {
                    waveform
                }
            }
            .animation(.easeInOut(duration: 0.3), value: Coaching(sample) == nil)
        }
        .sensoryFeedback(.success, trigger: trusted) { old, new in !old && new }
    }

    private var waveform: some View {
        Chart(history) { s in
            LineMark(x: .value("Time", s.time), y: .value("Pulse", s.pulse))
                .foregroundStyle(.orange)
                .interpolationMethod(.catmullRom)
        }
        .chartYScale(domain: -60...60)
        .chartXScale(domain: .automatic(includesZero: false))
        .chartXAxis(.hidden)
        .chartYAxis(.hidden)
        .frame(height: 80)
        .opacity(trusted ? 1 : 0.5)
        .accessibilityLabel("Pulse waveform")
    }
}

/// Ring that fills with signal quality: full orange = trust the number.
struct ConfidenceRing: View {
    let quality: Int
    let moving: Bool
    let onSkin: Bool

    private var level: (word: String, color: Color) {
        let floor = moving ? 25 : 35
        if !onSkin || quality < floor { return ("Low", .secondary) }
        if quality < 60 { return ("OK", .orange.opacity(0.7)) }
        return ("High", .orange)
    }

    var body: some View {
        VStack(spacing: 6) {
            Gauge(value: Double(onSkin ? quality : 0), in: 0...100) {
                EmptyView()
            } currentValueLabel: {
                Image(systemName: onSkin ? "waveform.path.ecg" : "hand.raised.slash")
                    .foregroundStyle(level.color)
            }
            .gaugeStyle(.accessoryCircularCapacity)
            .tint(level.color)
            .scaleEffect(1.25)
            .frame(width: 70, height: 70)
            Text(level.word)
                .font(.caption.weight(.semibold))
                .foregroundStyle(level.color)
        }
        .accessibilityElement()
        .accessibilityLabel("Signal \(level.word), \(quality) percent")
    }
}

struct CoachBanner: View {
    let coach: Coaching

    var body: some View {
        HStack(spacing: 12) {
            art
                .scaleEffect(0.55)
                .frame(width: 96, height: 64)
            Text(coach.title)
                .font(.headline)
            Spacer(minLength: 0)
        }
        .padding(8)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(Color.orange.opacity(0.1), in: .rect(cornerRadius: 14))
    }

    @ViewBuilder private var art: some View {
        switch coach {
        case .offSkin: SensorToSkinArt()
        case .tighten: SnugArt()
        case .holdStill:
            Image(systemName: "hand.raised.fill")
                .font(.system(size: 80))
                .foregroundStyle(.orange)
                .symbolEffect(.pulse)
        case .finding:
            Image(systemName: "waveform.path.ecg")
                .font(.system(size: 80))
                .foregroundStyle(.orange)
                .symbolEffect(.variableColor.iterative)
        }
    }
}

// MARK: - Today

struct TodayCard: View {
    let link: SensorLink
    let history: History
    @AppStorage(Key.stepGoal) private var goal = 8000

    var body: some View {
        let today = history.today
        Card {
            VStack(alignment: .leading, spacing: 14) {
                CardHeader(title: "Today", symbol: "sun.max.fill")
                HStack(spacing: 20) {
                    StepRing(steps: history.todaySteps, goal: goal)
                        .frame(width: 128, height: 128)
                    VStack(alignment: .leading, spacing: 12) {
                        stat(symbol: "flame.fill", value: history.todayTotalKcal, unit: "kcal",
                             detail: "\(Int(history.todayActiveKcal)) active")
                        stat(symbol: "bolt.heart.fill", value: today.activeMinutes, unit: "min",
                             detail: "active")
                        if let resting = today.resting {
                            stat(symbol: "bed.double.fill", value: resting, unit: "bpm", detail: "resting")
                        }
                    }
                    Spacer(minLength: 0)
                }
                if history.todayActiveKcal > 0 {
                    SourceLine(fromHeart: today.mostlyFromHeart)
                }
                Divider()
                HStack {
                    Label("This session", systemImage: "timer")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                    Spacer()
                    Text(link.sessionSteps, format: .number)
                        .font(.subheadline.weight(.semibold))
                        .monospacedDigit()
                    Text("steps").font(.subheadline).foregroundStyle(.secondary)
                    Button("Reset", systemImage: "arrow.counterclockwise") { link.resetSteps() }
                        .labelStyle(.iconOnly)
                        .buttonStyle(.borderless)
                        .accessibilityLabel("Reset session steps")
                }
            }
        }
    }

    private func stat(symbol: String, value: Double, unit: String, detail: String) -> some View {
        HStack(alignment: .center, spacing: 6) {
            Image(systemName: symbol)
                .foregroundStyle(.orange)
                .frame(width: 20)
            Text(Int(value.rounded()), format: .number)
                .font(.title3.weight(.bold))
                .monospacedDigit()
                .fixedSize()
            VStack(alignment: .leading, spacing: 0) {
                Text(unit).font(.caption2.weight(.semibold)).foregroundStyle(.secondary)
                Text(detail).font(.caption2).foregroundStyle(.secondary)
            }
            .lineLimit(1)
        }
    }
}

/// One short line on where the calorie number comes from.
struct SourceLine: View {
    let fromHeart: Bool

    var body: some View {
        Label(fromHeart ? "Active calories from heart rate" : "Active calories from steps",
              systemImage: fromHeart ? "heart.fill" : "shoeprints.fill")
            .font(.caption)
            .foregroundStyle(.secondary)
    }
}

/// Steps toward the daily goal as a ring.
struct StepRing: View {
    let steps: Int
    let goal: Int
    var lineWidth: CGFloat = 14

    private var progress: Double { Double(steps) / Double(max(1, goal)) }

    var body: some View {
        ZStack {
            Circle().stroke(Color.orange.opacity(0.15), lineWidth: lineWidth)
            Circle()
                .trim(from: 0, to: min(1, progress))
                .stroke(Color.orange.gradient, style: StrokeStyle(lineWidth: lineWidth, lineCap: .round))
                .rotationEffect(.degrees(-90))
            if progress > 1 {
                Circle()
                    .trim(from: 0, to: min(1, progress - 1))
                    .stroke(Color.orange.opacity(0.55), style: StrokeStyle(lineWidth: lineWidth * 0.45, lineCap: .round))
                    .rotationEffect(.degrees(-90))
            }
            VStack(spacing: 2) {
                Image(systemName: progress >= 1 ? "star.fill" : "shoeprints.fill")
                    .font(.caption)
                    .foregroundStyle(.orange)
                Text(steps, format: .number)
                    .font(.title3.weight(.bold))
                    .monospacedDigit()
                    .minimumScaleFactor(0.6)
                    .lineLimit(1)
                Text("of \(goal.formatted())")
                    .font(.caption2)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
            }
            .frame(maxWidth: 84)
        }
        .animation(.spring, value: steps)
        .accessibilityElement()
        .accessibilityLabel("\(steps) of \(goal) steps")
    }
}

// MARK: - Activity and recording

struct ActivityCard: View {
    let sample: Sample

    var body: some View {
        let kind = ActivityKind(sample.activity)
        Card {
            VStack(alignment: .leading, spacing: 8) {
                CardHeader(title: "Activity", symbol: "figure.walk.motion")
                Image(systemName: kind.symbol)
                    .font(.system(size: 46))
                    .foregroundStyle(.orange)
                    .contentTransition(.symbolEffect(.replace))
                    .symbolEffect(.pulse, isActive: kind != .still)
                    .frame(maxWidth: .infinity, minHeight: 60)
                Text(kind.name).font(.headline)
                Text(sample.cadence > 0 ? "\(sample.cadence) steps/min" : " ")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
            }
        }
    }
}

struct RecordCard: View {
    let recorder: Recorder

    var body: some View {
        Card {
            VStack(alignment: .leading, spacing: 8) {
                HStack {
                    CardHeader(title: "Record", symbol: "record.circle")
                    NavigationLink {
                        RecordingsView(recorder: recorder)
                    } label: {
                        Image(systemName: "folder")
                    }
                    .buttonStyle(.borderless)
                    .accessibilityLabel("Saved recordings")
                }
                Button {
                    recorder.isRecording ? recorder.stop() : recorder.start()
                } label: {
                    ZStack {
                        Circle()
                            .fill(recorder.isRecording ? Color.red : Color.orange.opacity(0.15))
                            .frame(width: 60, height: 60)
                        Image(systemName: recorder.isRecording ? "stop.fill" : "circle.fill")
                            .font(.system(size: recorder.isRecording ? 22 : 28))
                            .foregroundStyle(recorder.isRecording ? Color.white : Color.red)
                            .contentTransition(.symbolEffect(.replace))
                    }
                    .frame(maxWidth: .infinity, minHeight: 60)
                }
                .buttonStyle(.plain)
                .accessibilityLabel(recorder.isRecording ? "Stop recording" : "Start recording")
                .sensoryFeedback(.impact, trigger: recorder.isRecording)
                Group {
                    if recorder.isRecording {
                        Text(recorder.startDate, style: .timer)
                            .monospacedDigit()
                            .foregroundStyle(.red)
                    } else {
                        Text("CSV")
                    }
                }
                .font(.headline)
                Text(recorder.isRecording ? "\(recorder.sampleCount.formatted()) rows" : "Every reading")
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .monospacedDigit()
            }
        }
    }
}

// MARK: - Motion

struct MotionCard: View {
    let link: SensorLink
    var open: () -> Void

    var body: some View {
        let s = link.latest
        Card {
            VStack(spacing: 10) {
                Button(action: open) {
                    HStack {
                        CardHeader(title: "Motion", symbol: "gyroscope")
                        Image(systemName: "chevron.right").font(.caption.weight(.bold)).foregroundStyle(.tertiary)
                    }
                }
                .buttonStyle(.plain)
                HousingView(sample: s)
                    .frame(height: 210)
                    .contentShape(.rect)
                    .onTapGesture(perform: open)
                HStack {
                    AngleTile(name: "Yaw", value: s.yaw, color: .orange)
                    AngleTile(name: "Pitch", value: s.pitch, color: .primary)
                    AngleTile(name: "Roll", value: s.roll, color: .gray)
                }
            }
        }
    }
}

struct AngleTile: View {
    let name: String
    let value: Double
    let color: Color

    var body: some View {
        VStack(spacing: 2) {
            Text(name).font(.caption).foregroundStyle(.secondary)
            Text(String(format: "%.0f°", value))
                .font(.title3.weight(.semibold))
                .monospacedDigit()
                .foregroundStyle(color)
        }
        .frame(maxWidth: .infinity)
    }
}

/// Full-size 3D band, the 10 s angle graph and calibration.
struct MotionView: View {
    let link: SensorLink
    @AppStorage(Key.mount) private var mount = Mount.defaultRaw
    @AppStorage(Key.hasNeutral) private var hasNeutral = false
    @AppStorage(Key.neutralPitch) private var neutralPitch = 0.0
    @AppStorage(Key.neutralRoll) private var neutralRoll = 0.0
    @State private var setCount = 0

    private let colors: KeyValuePairs<String, Color> = ["Yaw": .orange, "Pitch": .primary, "Roll": .gray]

    var body: some View {
        let s = link.latest
        ScrollView {
            VStack(spacing: 14) {
                Card {
                    VStack(spacing: 10) {
                        HousingView(sample: s)
                            .frame(height: 300)
                        HStack {
                            AngleTile(name: "Yaw", value: s.yaw, color: .orange)
                            AngleTile(name: "Pitch", value: s.pitch, color: .primary)
                            AngleTile(name: "Roll", value: s.roll, color: .gray)
                        }
                    }
                }
                Card {
                    VStack(spacing: 14) {
                        HStack(spacing: 8) {
                            TimePoseArt()
                                .scaleEffect(0.7)
                                .frame(width: 120, height: 80)
                            VStack(alignment: .leading, spacing: 8) {
                                Text("Hold it like checking the time")
                                    .font(.subheadline.weight(.semibold))
                                Button("Set as neutral", systemImage: "scope") {
                                    neutralPitch = s.pitch
                                    neutralRoll = s.roll
                                    hasNeutral = true
                                    link.zeroYaw()
                                    setCount += 1
                                }
                                .buttonStyle(.borderedProminent)
                                .sensoryFeedback(.success, trigger: setCount)
                            }
                            Spacer(minLength: 0)
                        }
                        HStack {
                            Button("Zero yaw", systemImage: "arrow.triangle.2.circlepath") { link.zeroYaw() }
                            Spacer()
                            if hasNeutral {
                                Button("Clear neutral", systemImage: "xmark.circle") { hasNeutral = false }
                            }
                        }
                        .buttonStyle(.bordered)
                    }
                }
                Card {
                    VStack(alignment: .leading, spacing: 8) {
                        HStack {
                            Label("Chip inside", systemImage: "cpu")
                                .font(.subheadline.weight(.semibold))
                            Spacer()
                            Picker("Chip inside", selection: $mount) {
                                ForEach(Mount.all) { Text($0.label).tag($0.raw) }
                            }
                            .labelsHidden()
                        }
                        Text("Tilt the band. Pick the one that moves the same way.")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                }
                Card {
                    VStack(alignment: .leading, spacing: 8) {
                        CardHeader(title: "Last 10 s", symbol: "chart.xyaxis.line")
                        Chart {
                            ForEach(link.history) { sample in
                                LineMark(x: .value("Time", sample.time), y: .value("Degrees", sample.yaw),
                                         series: .value("Axis", "Yaw"))
                                    .foregroundStyle(by: .value("Axis", "Yaw"))
                                LineMark(x: .value("Time", sample.time), y: .value("Degrees", sample.pitch),
                                         series: .value("Axis", "Pitch"))
                                    .foregroundStyle(by: .value("Axis", "Pitch"))
                                LineMark(x: .value("Time", sample.time), y: .value("Degrees", sample.roll),
                                         series: .value("Axis", "Roll"))
                                    .foregroundStyle(by: .value("Axis", "Roll"))
                            }
                        }
                        .chartForegroundStyleScale(colors)
                        .chartYScale(domain: -180...180)
                        .chartXScale(domain: .automatic(includesZero: false))
                        .chartXAxis(.hidden)
                        .frame(height: 150)
                    }
                }
            }
            .padding(16)
            .frame(maxWidth: 640)
            .frame(maxWidth: .infinity)
        }
        .background(Color.pageBackground)
        .navigationTitle("Motion")
    }
}
