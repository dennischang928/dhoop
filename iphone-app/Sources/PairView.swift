import SwiftUI

/// Finding and connecting to the band: searching → found → connected.
/// Used in setup and on the Now tab while no band is connected.
struct PairView: View {
    let link: SensorLink
    var compact = false
    @AppStorage(Key.demoMode) private var demoMode = false
    @AppStorage(Key.bandName) private var bandName = "Dhoop"

    private enum Phase { case blocked, searching, found, connecting, connected }

    private var phase: Phase {
        switch link.state {
        case .poweredOff, .unauthorized, .unsupported: .blocked
        case .connected, .reconnecting: .connected
        case .connecting: .connecting
        default: link.devices.isEmpty ? .searching : .found
        }
    }

    var body: some View {
        VStack(spacing: 24) {
            hero
                .frame(height: compact ? 190 : 230)
            Group {
                switch phase {
                case .blocked: blocked
                case .searching: searching
                case .found: deviceList
                case .connecting: connecting
                case .connected: connected
                }
            }
            .transition(.opacity.combined(with: .scale(scale: 0.95)))
        }
        .animation(.spring(duration: 0.4), value: phase)
        .sensoryFeedback(.success, trigger: phase == .connected) { old, new in !old && new }
    }

    // MARK: Pieces

    private var hero: some View {
        ZStack {
            if phase == .searching || phase == .connecting {
                RadarRings()
                    .frame(width: 220, height: 220)
            }
            BandGlyph(size: 92)
            if phase == .connected {
                Image(systemName: "checkmark.circle.fill")
                    .font(.system(size: 44))
                    .symbolRenderingMode(.palette)
                    .foregroundStyle(.white, .orange)
                    .background(Circle().fill(Color.pageBackground).padding(2))
                    .offset(x: 40, y: 50)
                    .transition(.scale.combined(with: .opacity))
                    .symbolEffect(.bounce, value: phase == .connected)
            }
        }
    }

    private var blocked: some View {
        let (title, symbol): (String, String) = switch link.state {
        case .poweredOff: ("Bluetooth is off", "antenna.radiowaves.left.and.right.slash")
        case .unauthorized: ("Allow Bluetooth in Settings", "lock.fill")
        default: ("No Bluetooth here", "exclamationmark.triangle.fill")
        }
        return VStack(spacing: 14) {
            Label(title, systemImage: symbol)
                .font(.headline)
            demoButton
        }
    }

    private var searching: some View {
        VStack(spacing: 16) {
            Text("Looking for your band").font(.headline)
            HStack(spacing: 28) {
                tip("power", "Turn it on")
                tip("iphone.radiowaves.left.and.right", "Keep it close")
            }
            demoButton
        }
    }

    private func tip(_ symbol: String, _ text: String) -> some View {
        VStack(spacing: 6) {
            Image(systemName: symbol)
                .font(.title2)
                .foregroundStyle(.orange)
                .symbolEffect(.pulse)
                .frame(height: 30)
            Text(text).font(.caption).foregroundStyle(.secondary)
        }
    }

    private var deviceList: some View {
        VStack(spacing: 10) {
            Text("Tap your band").font(.headline)
            ForEach(link.devices) { device in
                Button {
                    link.connect(device)
                } label: {
                    HStack(spacing: 12) {
                        BandGlyph(size: 30)
                        Text(device.name).font(.body.weight(.semibold))
                        Spacer()
                        Image(systemName: "cellularbars", variableValue: signal(device.rssi))
                            .foregroundStyle(.orange)
                        Image(systemName: "chevron.right").foregroundStyle(.tertiary)
                    }
                    .padding(.horizontal, 16)
                    .padding(.vertical, 10)
                    .background(Color.cardBackground, in: .rect(cornerRadius: 16))
                }
                .buttonStyle(.plain)
            }
        }
        .frame(maxWidth: 420)
    }

    private var connecting: some View {
        VStack(spacing: 14) {
            Label {
                Text("Connecting")
            } icon: {
                ProgressView()
            }
            .font(.headline)
            Button("Cancel", role: .cancel) { link.disconnect() }
        }
    }

    private var connected: some View {
        VStack(spacing: 6) {
            Text(link.isDemo ? "Demo band connected" : "\(bandName) connected")
                .font(.headline)
            if link.isDemo {
                DemoBadge()
            }
        }
    }

    @ViewBuilder private var demoButton: some View {
        if !demoMode {
            Button("Try the demo", systemImage: "sparkles") { demoMode = true }
                .buttonStyle(.bordered)
        }
    }

    /// RSSI to 0…1 for the signal bars (−95 dBm weak, −50 dBm strong).
    private func signal(_ rssi: Int) -> Double {
        min(1, max(0.05, Double(rssi + 95) / 45))
    }
}
