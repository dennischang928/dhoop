import SwiftUI

/// Root: three tabs, plus the setup flow on first launch.
struct ContentView: View {
    let history: History
    @State private var link = SensorLink()
    @State private var tab: AppTab
    @State private var showSetup = false
    @AppStorage(Key.hasOnboarded) private var hasOnboarded = false
    @AppStorage(Key.demoMode) private var demoMode = false
    @Environment(\.scenePhase) private var scenePhase

    enum AppTab: String { case now, trends, settings }

    init(history: History) {
        self.history = history
        // `-startTab trends` on the command line opens a tab (for screenshots).
        _tab = State(initialValue: AppTab(rawValue: UserDefaults.standard.string(forKey: "startTab") ?? "") ?? .now)
    }

    var body: some View {
        TabView(selection: $tab) {
            NowView(link: link, history: history)
                .tabItem { Label("Now", systemImage: "heart.text.square.fill") }
                .tag(AppTab.now)
            TrendsView(history: history)
                .tabItem { Label("Trends", systemImage: "chart.bar.fill") }
                .tag(AppTab.trends)
            SettingsView(link: link, history: history) { showSetup = true }
                .tabItem { Label("Settings", systemImage: "gearshape.fill") }
                .tag(AppTab.settings)
        }
        .onAppear {
            link.onSample = { [history] in history.ingest($0) }
            showSetup = !hasOnboarded
            setDemo(demoMode)
            Task { await history.refresh() }
        }
        .onChange(of: demoMode) { _, on in setDemo(on) }
        .onChange(of: link.state) { _, state in
            // Close the minute in progress when the stream stops.
            if state != .connected && state != .reconnecting { history.flush() }
        }
        .onChange(of: scenePhase) { _, phase in
            // Save buffered rows in case the app is closed while in the background.
            if phase == .background {
                link.recorder.flush()
                history.flush()
            }
        }
        #if os(iOS)
        .fullScreenCover(isPresented: $showSetup) { setup }
        #else
        .sheet(isPresented: $showSetup) { setup.frame(width: 480, height: 760) }
        #endif
    }

    private var setup: some View {
        OnboardingView(link: link) {
            hasOnboarded = true
            showSetup = false
        }
    }

    /// Turns the fake band on or off. The first time Demo is on, it also makes
    /// five weeks of history so the charts have something to show.
    private func setDemo(_ on: Bool) {
        history.flush()
        if on {
            link.startDemo()
            Task {
                if await history.store().count(demo: true) == 0 {
                    _ = await history.fillDemo(days: 35)
                }
            }
        } else {
            link.stopDemo()
        }
        Task { await history.refresh() }
    }
}

// MARK: - Recordings

struct RecordingsView: View {
    let recorder: Recorder

    var body: some View {
        List {
            ForEach(recorder.recordings) { recording in
                HStack {
                    VStack(alignment: .leading) {
                        Text(recording.date, format: .dateTime.month().day().hour().minute().second())
                        Text("\(Duration.seconds(recording.duration).formatted(.time(pattern: .hourMinuteSecond))) · \(Int64(recording.size).formatted(.byteCount(style: .file)))")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                    ShareLink(item: recording.url) {
                        Label("Export", systemImage: "square.and.arrow.up")
                            .labelStyle(.iconOnly)
                    }
                    .buttonStyle(.borderless)
                }
                .contextMenu {
                    Button("Delete", systemImage: "trash", role: .destructive) {
                        recorder.delete(recording)
                    }
                }
            }
            .onDelete { recorder.delete(at: $0) }
        }
        .overlay {
            if recorder.recordings.isEmpty {
                ContentUnavailableView("No Recordings", systemImage: "waveform",
                                       description: Text("Connect to your band and turn on Record."))
            }
        }
        .navigationTitle("Recordings")
        .onAppear { recorder.refresh() }
    }
}
