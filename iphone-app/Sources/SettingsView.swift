import SwiftUI

struct SettingsView: View {
    let link: SensorLink
    let history: History
    var runSetup: () -> Void

    @AppStorage(Key.bandName) private var bandName = "Dhoop"
    @AppStorage(Key.stepGoal) private var goal = 8000
    @AppStorage(Key.demoMode) private var demoMode = false
    @AppStorage(Key.mount) private var mount = Mount.defaultRaw
    @AppStorage(Key.hasNeutral) private var hasNeutral = false
    @State private var demoWork: String?
    @State private var confirmClear = false
    // `-openHelp YES` / `-scrollTo help` on the command line (for screenshots).
    @State private var showHelp = UserDefaults.standard.bool(forKey: "openHelp")

    var body: some View {
        NavigationStack {
            ScrollViewReader { proxy in
            Form {
                Section {
                    HStack(spacing: 14) {
                        BandGlyph(size: 44)
                        VStack(alignment: .leading, spacing: 4) {
                            TextField("Name", text: $bandName)
                                .font(.headline)
                            StatusPill(link: link)
                        }
                    }
                    if link.state == .connected && !link.isDemo {
                        Button("Disconnect", systemImage: "xmark.circle", role: .destructive) { link.disconnect() }
                    }
                } header: {
                    Text("Band")
                }

                Section("You") {
                    NavigationLink {
                        ScrollView {
                            ProfileFields().padding(16)
                        }
                        .background(Color.pageBackground)
                        .navigationTitle("Profile")
                    } label: {
                        Label("Profile", systemImage: "person.crop.circle")
                    }
                    Stepper(value: $goal, in: 1000...30000, step: 500) {
                        Label {
                            Text("Step goal  ") + Text(goal.formatted()).fontWeight(.semibold)
                        } icon: {
                            Image(systemName: "shoeprints.fill")
                        }
                    }
                }

                Section("Motion") {
                    Picker(selection: $mount) {
                        ForEach(Mount.all) { Text($0.label).tag($0.raw) }
                    } label: {
                        Label("Chip inside", systemImage: "cpu")
                    }
                    if hasNeutral {
                        Button("Clear neutral pose", systemImage: "scope") { hasNeutral = false }
                    }
                }

                Section("Data") {
                    NavigationLink {
                        RecordingsView(recorder: link.recorder)
                    } label: {
                        Label("Recordings", systemImage: "waveform")
                    }
                    ShareLink(item: HistoryCSV(history: history),
                              preview: SharePreview("Dhoop history", image: Image(systemName: "tablecells"))) {
                        Label("Export history (CSV)", systemImage: "square.and.arrow.up")
                    }
                }

                Section {
                    Toggle(isOn: $demoMode) {
                        Label {
                            HStack { Text("Demo mode"); if demoMode { DemoBadge() } }
                        } icon: {
                            Image(systemName: "sparkles")
                        }
                    }
                    if demoMode {
                        Button {
                            run("Filling…") { _ = await history.fillDemo(days: 35) }
                        } label: {
                            Label("Fill 5 weeks of history", systemImage: "calendar.badge.plus")
                        }
                    }
                    Button(role: .destructive) {
                        confirmClear = true
                    } label: {
                        Label("Clear demo data", systemImage: "trash")
                    }
                    if let demoWork {
                        Label {
                            Text(demoWork)
                        } icon: {
                            ProgressView()
                        }
                        .foregroundStyle(.secondary)
                    }
                } header: {
                    Text("Demo")
                } footer: {
                    Text("A fake band and made-up history. Your real data stays separate.")
                }
                .disabled(demoWork != nil)
                .confirmationDialog("Delete all demo history?", isPresented: $confirmClear, titleVisibility: .visible) {
                    Button("Delete demo data", role: .destructive) {
                        run("Clearing…") { await history.clearDemo() }
                    }
                }

                Section {
                    NavigationLink {
                        HelpView()
                    } label: {
                        Label("How it works", systemImage: "questionmark.circle")
                    }
                    Button("Run setup again", systemImage: "arrow.counterclockwise", action: runSetup)
                        .id("help")
                }
            }
            .formStyle(.grouped)
            .task {
                guard let target = UserDefaults.standard.string(forKey: "scrollTo") else { return }
                try? await Task.sleep(for: .seconds(0.5))
                proxy.scrollTo(target, anchor: .bottom)
            }
            }
            .navigationDestination(isPresented: $showHelp) { HelpView() }
            .navigationTitle("Settings")
        }
    }

    private func run(_ label: String, _ work: @escaping () async -> Void) {
        demoWork = label
        Task {
            await work()
            demoWork = nil
        }
    }
}

// MARK: - Help

/// Picture-first explainer: wearing, the signal ring, activity icons, zones, controls.
struct HelpView: View {
    @AppStorage(Key.age) private var age = 20

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 22) {
                section("Wear it") { WearGuide() }

                section("Signal ring") {
                    HStack(spacing: 0) {
                        ring(85, "High", "Trust it")
                        ring(48, "OK", "Close")
                        ring(18, "Low", "Adjust", low: true)
                    }
                    .padding(.vertical, 12)
                    .background(Color.cardBackground, in: .rect(cornerRadius: 18))
                }

                section("Activity") {
                    HStack(spacing: 0) {
                        ForEach(ActivityKind.allCases, id: \.self) { kind in
                            VStack(spacing: 6) {
                                Image(systemName: kind.symbol)
                                    .font(.system(size: 30))
                                    .foregroundStyle(.orange)
                                    .frame(height: 40)
                                Text(kind.name).font(.caption)
                            }
                            .frame(maxWidth: .infinity)
                        }
                    }
                    .padding(.vertical, 14)
                    .background(Color.cardBackground, in: .rect(cornerRadius: 18))
                }

                section("Heart-rate zones") {
                    VStack(spacing: 6) {
                        ForEach(1...5, id: \.self) { z in
                            HStack {
                                Text("Z\(z)").font(.caption.weight(.bold)).frame(width: 26, alignment: .leading)
                                Capsule()
                                    .fill(zoneColor(z))
                                    .frame(width: 40 + CGFloat(z) * 34, height: 16)
                                Text("\(Energy.zoneFloor(z, age: age))+").font(.caption).foregroundStyle(.secondary)
                                Spacer()
                            }
                        }
                    }
                    .padding(14)
                    .background(Color.cardBackground, in: .rect(cornerRadius: 18))
                }

                section("Buttons") {
                    VStack(spacing: 12) {
                        control("scope", "Set as neutral", "Your resting pose")
                        control("arrow.triangle.2.circlepath", "Zero yaw", "Facing forward = 0°")
                        control("circle.fill", "Record", "Every reading to CSV", tint: .red)
                        control("square.and.arrow.up", "Export", "History as CSV")
                    }
                    .padding(14)
                    .background(Color.cardBackground, in: .rect(cornerRadius: 18))
                }
            }
            .padding(16)
            .frame(maxWidth: 640)
            .frame(maxWidth: .infinity)
        }
        .background(Color.pageBackground)
        .navigationTitle("How it works")
    }

    private func section<Content: View>(_ title: String, @ViewBuilder content: () -> Content) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Text(title).font(.headline).padding(.leading, 4)
            content()
        }
    }

    private func ring(_ q: Int, _ word: String, _ meaning: String, low: Bool = false) -> some View {
        VStack(spacing: 6) {
            Gauge(value: Double(q), in: 0...100) {
                EmptyView()
            } currentValueLabel: {
                Image(systemName: "waveform.path.ecg")
            }
            .gaugeStyle(.accessoryCircularCapacity)
            .tint(low ? Color.secondary : q < 60 ? Color.orange.opacity(0.7) : .orange)
            Text(word).font(.caption.weight(.bold))
            Text(meaning).font(.caption2).foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity)
    }

    private func control(_ symbol: String, _ title: String, _ meaning: String, tint: Color = .orange) -> some View {
        HStack(spacing: 12) {
            Image(systemName: symbol)
                .foregroundStyle(tint)
                .frame(width: 36, height: 36)
                .background(tint.opacity(0.12), in: .circle)
            Text(title).font(.subheadline.weight(.semibold))
            Spacer()
            Text(meaning).font(.caption).foregroundStyle(.secondary)
        }
    }
}
