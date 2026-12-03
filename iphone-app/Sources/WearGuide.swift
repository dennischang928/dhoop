import SwiftUI

/// Moves a view back and forth forever, for arrows that point at something.
struct Bob: ViewModifier {
    var dx: CGFloat = 0
    var dy: CGFloat = 6
    var duration = 0.8
    @State private var on = false

    func body(content: Content) -> some View {
        content
            .offset(x: on ? dx : 0, y: on ? dy : 0)
            .animation(.easeInOut(duration: duration).repeatForever(), value: on)
            .onAppear { on = true }
    }
}

extension View {
    func bob(dx: CGFloat = 0, dy: CGFloat = 6, duration: Double = 0.8) -> some View {
        modifier(Bob(dx: dx, dy: dy, duration: duration))
    }
}

// MARK: - Illustrations

/// Forearm seen from above with the band on the back of the wrist,
/// one finger-width up from the wrist bone.
struct BackOfWristArt: View {
    var mirrored = false
    var arrow = true

    var body: some View {
        ZStack {
            // Forearm and hand.
            Capsule()
                .fill(Color.skin)
                .frame(width: 125, height: 44)
                .offset(x: -18)
            Image(systemName: "hand.raised.fill")
                .font(.system(size: 46))
                .foregroundStyle(Color.skin)
                .rotationEffect(.degrees(90))
                .offset(x: 56)
            Circle()   // wrist bone
                .fill(Color.primary.opacity(0.18))
                .frame(width: 9)
                .offset(x: 30, y: -12)
            // Strap and pod.
            RoundedRectangle(cornerRadius: 4)
                .fill(Color.strap)
                .frame(width: 22, height: 58)
                .offset(x: 0)
            RoundedRectangle(cornerRadius: 8)
                .fill(Color.orange.gradient)
                .frame(width: 34, height: 36)
            if arrow {
                Image(systemName: "arrowtriangle.down.fill")
                    .font(.title3)
                    .foregroundStyle(.orange)
                    .offset(y: -48)
                    .bob(dy: 5)
            }
        }
        .scaleEffect(x: mirrored ? -1 : 1)
        .frame(width: 170, height: 110)
        .accessibilityHidden(true)
    }
}

/// Wrist cross-section: the sensor on the underside of the pod presses on the skin.
struct SensorToSkinArt: View {
    @State private var glow = false

    var body: some View {
        ZStack {
            Ellipse()
                .fill(Color.skin)
                .frame(width: 120, height: 64)
                .offset(y: 14)
            Ellipse()
                .stroke(Color.strap, lineWidth: 5)
                .frame(width: 128, height: 72)
                .offset(y: 14)
            RoundedRectangle(cornerRadius: 6)
                .fill(Color.orange.gradient)
                .frame(width: 52, height: 18)
                .offset(y: -27)
            // Sensor glow at the contact point.
            Circle()
                .fill(.red)
                .frame(width: 10)
                .shadow(color: .red, radius: glow ? 9 : 2)
                .scaleEffect(glow ? 1.25 : 0.9)
                .offset(y: -17)
                .animation(.easeInOut(duration: 0.7).repeatForever(), value: glow)
            Image(systemName: "arrow.down")
                .font(.headline.weight(.bold))
                .foregroundStyle(.orange)
                .offset(y: -52)
                .bob(dy: 4)
        }
        .frame(width: 170, height: 110)
        .onAppear { glow = true }
        .accessibilityHidden(true)
    }
}

/// Strap tightening around the wrist, with a loose / snug / tight meter.
struct SnugArt: View {
    @State private var squeeze = false

    var body: some View {
        VStack(spacing: 10) {
            ZStack {
                Ellipse()
                    .fill(Color.skin)
                    .frame(width: 92, height: 50)
                Ellipse()
                    .stroke(Color.strap, lineWidth: 5)
                    .frame(width: squeeze ? 97 : 112, height: squeeze ? 55 : 66)
                RoundedRectangle(cornerRadius: 5)
                    .fill(Color.orange.gradient)
                    .frame(width: 38, height: 13)
                    .offset(y: squeeze ? -30 : -36)
                HStack(spacing: 112) {
                    Image(systemName: "arrow.right")
                    Image(systemName: "arrow.left")
                }
                .font(.subheadline.weight(.bold))
                .foregroundStyle(.orange)
                .opacity(squeeze ? 1 : 0.4)
            }
            .animation(.easeInOut(duration: 1.1).repeatForever(), value: squeeze)
            .frame(height: 74)
            SnugMeter()
        }
        .frame(width: 170, height: 110)
        .onAppear { squeeze = true }
        .accessibilityHidden(true)
    }
}

/// Three-step meter with the needle on "snug".
struct SnugMeter: View {
    var body: some View {
        HStack(spacing: 3) {
            ForEach(["Loose", "Snug", "Tight"], id: \.self) { label in
                Text(label)
                    .font(.caption2.weight(label == "Snug" ? .bold : .regular))
                    .foregroundStyle(label == "Snug" ? Color.black : .secondary)
                    .frame(width: 46, height: 18)
                    .background(label == "Snug" ? Color.orange : Color.secondary.opacity(0.15),
                                in: .rect(cornerRadius: 5))
            }
        }
    }
}

/// Two hands to pick the wrist the band goes on.
struct WristChoice: View {
    @Binding var wrist: Wrist

    var body: some View {
        HStack(spacing: 18) {
            ForEach(Wrist.allCases) { w in
                Button {
                    wrist = w
                } label: {
                    VStack(spacing: 4) {
                        Image(systemName: "hand.raised.fill")
                            .font(.system(size: 40))
                            .scaleEffect(x: w == .left ? 1 : -1)
                            .symbolEffect(.bounce, value: wrist == w)
                        Text(w == .left ? "Left" : "Right")
                            .font(.caption.weight(.semibold))
                    }
                    .foregroundStyle(wrist == w ? Color.orange : Color.secondary.opacity(0.6))
                    .frame(width: 64, height: 76)
                    .background(wrist == w ? Color.orange.opacity(0.12) : .clear, in: .rect(cornerRadius: 14))
                }
                .buttonStyle(.plain)
                .accessibilityAddTraits(wrist == w ? .isSelected : [])
            }
        }
        .frame(width: 170, height: 110)
    }
}

/// Arm held up as if checking the time, eye looking at the band.
struct TimePoseArt: View {
    var body: some View {
        ZStack {
            BackOfWristArt(arrow: false)
                .scaleEffect(0.8)
                .offset(y: 16)
            Image(systemName: "eye.fill")
                .font(.title2)
                .foregroundStyle(.orange)
                .offset(x: 4, y: -36)
                .bob(dy: 3, duration: 1.2)
        }
        .frame(width: 170, height: 110)
        .accessibilityHidden(true)
    }
}

// MARK: - Guide

/// How to wear the band: four pictures with two-word captions.
struct WearGuide: View {
    @AppStorage(Key.wrist) private var wrist = Wrist.left

    var body: some View {
        LazyVGrid(columns: [GridItem(.flexible(), spacing: 12), GridItem(.flexible(), spacing: 12)], spacing: 12) {
            tile("Back of wrist", "1 finger above the bone") { BackOfWristArt(mirrored: wrist == .right) }
            tile("Sensor on skin", "Red light faces down") { SensorToSkinArt() }
            tile("Snug", "No light gets in") { SnugArt() }
            tile("Pick a wrist", "Either works") { WristChoice(wrist: $wrist) }
        }
    }

    private func tile<Art: View>(_ title: String, _ detail: String, @ViewBuilder art: () -> Art) -> some View {
        VStack(spacing: 6) {
            art()
                .frame(maxWidth: .infinity)
                .frame(height: 110)
                .clipped()
            Text(title).font(.subheadline.weight(.semibold))
            Text(detail).font(.caption).foregroundStyle(.secondary)
        }
        .padding(.vertical, 12)
        .padding(.horizontal, 6)
        .frame(maxWidth: .infinity)
        .background(Color.cardBackground, in: .rect(cornerRadius: 18))
    }
}
