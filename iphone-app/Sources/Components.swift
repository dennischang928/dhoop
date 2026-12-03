import SwiftUI

// MARK: - Theme

extension Color {
    #if os(iOS)
    static let pageBackground = Color(uiColor: .systemGroupedBackground)
    static let cardBackground = Color(uiColor: .secondarySystemGroupedBackground)
    /// Neutral warm tone for drawn arms and wrists.
    static let skin = Color(uiColor: UIColor { $0.userInterfaceStyle == .dark
        ? UIColor(red: 0.36, green: 0.30, blue: 0.27, alpha: 1)
        : UIColor(red: 0.94, green: 0.85, blue: 0.78, alpha: 1) })
    #else
    static let pageBackground = Color(nsColor: .windowBackgroundColor)
    static let cardBackground = Color(nsColor: .controlBackgroundColor)
    static let skin = Color(nsColor: NSColor(name: nil) { $0.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        ? NSColor(red: 0.36, green: 0.30, blue: 0.27, alpha: 1)
        : NSColor(red: 0.94, green: 0.85, blue: 0.78, alpha: 1) })
    #endif
    static let strap = Color.primary.opacity(0.8)
}

/// Rounded panel used on the dashboard and trends screens.
struct Card<Content: View>: View {
    var padding: CGFloat = 16
    @ViewBuilder var content: Content

    var body: some View {
        content
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(Color.cardBackground, in: .rect(cornerRadius: 22))
    }
}

/// Small caption with an icon, for card headers.
struct CardHeader: View {
    let title: String
    let symbol: String
    var trailing: String? = nil

    var body: some View {
        HStack {
            Label(title, systemImage: symbol)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(.orange)
            Spacer()
            if let trailing {
                Text(trailing).font(.caption).foregroundStyle(.secondary)
            }
        }
    }
}

// MARK: - Progress dots

struct ProgressDots: View {
    let count: Int
    let current: Int

    var body: some View {
        HStack(spacing: 6) {
            ForEach(0..<count, id: \.self) { i in
                Capsule()
                    .fill(i == current ? Color.orange : i < current ? Color.orange.opacity(0.45) : Color.secondary.opacity(0.25))
                    .frame(width: i == current ? 22 : 8, height: 8)
            }
        }
        .animation(.spring(duration: 0.35), value: current)
        .accessibilityElement()
        .accessibilityLabel("Step \(current + 1) of \(count)")
    }
}

// MARK: - Status pill

struct StatusPill: View {
    let link: SensorLink

    var body: some View {
        HStack(spacing: 6) {
            switch link.state {
            case .connected:
                Circle().fill(.orange).frame(width: 8, height: 8)
                Text("Connected")
            case .reconnecting:
                ProgressView().controlSize(.mini)
                Text("Reconnecting")
            default:
                Image(systemName: "antenna.radiowaves.left.and.right.slash")
                Text("Not connected")
            }
            if link.isDemo {
                DemoBadge()
            }
        }
        .font(.subheadline.weight(.medium))
        .padding(.horizontal, 12)
        .padding(.vertical, 6)
        .background(.thinMaterial, in: .capsule)
    }
}

struct DemoBadge: View {
    var body: some View {
        Text("DEMO")
            .font(.caption2.weight(.heavy))
            .padding(.horizontal, 6)
            .padding(.vertical, 2)
            .foregroundStyle(.black)
            .background(.orange, in: .capsule)
            .accessibilityLabel("Demo mode")
    }
}

// MARK: - Band glyph

/// The band drawn flat: orange pod on a dark strap. Used in setup and help.
struct BandGlyph: View {
    var size: CGFloat = 120
    var showSensor = false

    var body: some View {
        ZStack {
            Capsule()
                .fill(Color.strap)
                .frame(width: size * 0.42, height: size * 1.25)
            RoundedRectangle(cornerRadius: size * 0.16)
                .fill(Color.orange.gradient)
                .frame(width: size * 0.62, height: size * 0.7)
                .shadow(color: .orange.opacity(0.35), radius: size * 0.08, y: size * 0.03)
            if showSensor {
                Circle()
                    .fill(.red.opacity(0.85))
                    .frame(width: size * 0.12)
                    .shadow(color: .red, radius: size * 0.06)
            }
        }
        .frame(width: size, height: size * 1.25)
        .accessibilityHidden(true)
    }
}

/// Radar rings that spread out from the middle while searching.
struct RadarRings: View {
    var active = true
    @State private var spread = false

    var body: some View {
        ZStack {
            ForEach(0..<3, id: \.self) { i in
                Circle()
                    .stroke(Color.orange.opacity(0.5), lineWidth: 2)
                    .scaleEffect(spread ? 1 : 0.35)
                    .opacity(active && !spread ? 1 : 0)
                    .animation(active ? .easeOut(duration: 2.4).repeatForever(autoreverses: false).delay(Double(i) * 0.8) : .default,
                               value: spread)
            }
        }
        .onAppear { spread = active }
        .onChange(of: active) { _, on in spread = on }
        .accessibilityHidden(true)
    }
}

// MARK: - Activity

enum ActivityKind: Int, CaseIterable {
    case still, moving, walking, running

    init(_ raw: Int) { self = ActivityKind(rawValue: min(3, max(0, raw))) ?? .still }

    var name: String {
        switch self {
        case .still: "Still"
        case .moving: "Moving"
        case .walking: "Walking"
        case .running: "Running"
        }
    }

    var symbol: String {
        switch self {
        case .still: "figure.stand"
        case .moving: "figure.wave"
        case .walking: "figure.walk"
        case .running: "figure.run"
        }
    }
}

/// Orange shades for heart-rate zones 1–5.
func zoneColor(_ zone: Int) -> Color {
    Color.orange.opacity([0.3, 0.45, 0.62, 0.8, 1][min(4, max(0, zone - 1))])
}
