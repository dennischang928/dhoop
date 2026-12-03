import Foundation

/// Fake band for Demo mode: produces the same text lines the board sends,
/// 25 per second, so they go through the normal parser and every screen.
///
/// It cycles through still, walking, moving and running so the heart rate,
/// signal quality, steps and orientation all change over a couple of minutes.
final class DemoFeed {
    private static let dt = 1.0 / 25
    /// (activity, seconds). 0 still, 1 moving, 2 walking, 3 running.
    private static let plan: [(Int, Double)] = [(2, 45), (0, 30), (1, 8), (2, 35), (3, 30), (0, 40), (1, 6)]

    private var t = 0.0
    private var segment = 0
    private var segmentLeft = DemoFeed.plan[0].1
    private var bpm = 92.0
    private var beat = 0.0
    private var boardSteps = 0
    private var stepFraction = 0.0
    private var yaw = 0.0, yawZero = 0.0
    private var quality = 70.0

    private var activity: Int { Self.plan[segment].0 }

    func zeroYaw() { yawZero = yaw }

    func nextLine() -> String {
        let dt = Self.dt
        t += dt
        segmentLeft -= dt
        if segmentLeft <= 0 {
            segment = (segment + 1) % Self.plan.count
            segmentLeft = Self.plan[segment].1
        }

        // Heart rate drifts toward a target for the current activity.
        let target: Double = [64, 80, 98, 142][activity]
        bpm += (target - bpm) * dt / 8 + .random(in: -0.15...0.15)
        beat += bpm / 60 * dt * 2 * .pi
        let noise = activity == 0 ? 1.5 : 6.0
        let pulse = 30 * (sin(beat) + 0.4 * sin(2 * beat - 0.8)) + .random(in: -noise...noise)

        let qTarget: Double = [80, 45, 55, 34][activity]
        quality += (qTarget - quality) * dt / 2 + .random(in: -2...2)
        let q = Int(min(100, max(0, quality)))

        // Steps and cadence.
        let cadence: Double = activity == 2 ? 108 + 4 * sin(t / 7) : activity == 3 ? 164 : 0
        stepFraction += cadence / 60 * dt
        boardSteps += Int(stepFraction)
        stepFraction -= Double(Int(stepFraction))

        // Orientation: the forearm swings with each stride; yaw only moves while moving.
        let stride = cadence / 120 * 2 * .pi * t
        let swing: Double = [0, 6, 18, 32][activity]
        let pitch = 4 * sin(t * 0.31) + swing * sin(stride)
        let roll = 6 * sin(t * 0.23 + 1) + swing * 0.3 * cos(stride)
        if activity > 0 { yaw += 12 * sin(t * 0.09) * dt }
        var shownYaw = yaw - yawZero
        if shownYaw > 180 { shownYaw -= 360 }
        if shownYaw < -180 { shownYaw += 360 }

        let reported = t < 3 ? 0 : bpm   // the board needs a few seconds to lock on
        return String(format: "yaw:%.1f,pitch:%.1f,roll:%.1f,bpm:%.0f,pulse:%.1f,ir_k:%.1f,q:%d,mot:%d,steps:%d,act:%d,spm:%d",
                      shownYaw, pitch, roll, reported, pulse, 115 + Double.random(in: -2...2), q,
                      activity > 0 ? 1 : 0, boardSteps, activity, Int(cadence))
    }
}

/// Made-up minute history for screenshots and the Simulator: a student's
/// days with walks between classes, a quiet study block and some runs.
enum DemoHistory {
    static func minutes(days: Int, until now: Date, profile: Profile) -> [MinuteData] {
        let cal = Calendar.current
        let today = cal.startOfDay(for: now)
        var out: [MinuteData] = []
        out.reserveCapacity(days * 950)
        for back in stride(from: days - 1, through: 0, by: -1) {
            guard let dayStart = cal.date(byAdding: .day, value: -back, to: today) else { continue }
            var rng = SplitMix(seed: UInt64(dayStart.timeIntervalSince1970))
            out += day(dayStart, now: now, profile: profile, rng: &rng)
        }
        return out
    }

    // Minute types for one day.
    private static let off = -1, still = 0, moving = 1, walking = 2, running = 3, quiet = 4

    private static func day(_ dayStart: Date, now: Date, profile: Profile, rng: inout SplitMix) -> [MinuteData] {
        var type = [Int](repeating: off, count: 1440)
        let wake = 7 * 60 + Int.random(in: 0...75, using: &rng)
        let sleep = 22 * 60 + 30 + Int.random(in: 0...70, using: &rng)
        for m in wake..<sleep { type[m] = still }

        func mark(_ start: Int, _ length: Int, _ kind: Int) {
            let a = max(wake, start), b = min(sleep, start + length)
            guard a < b else { return }
            for m in a..<b { type[m] = kind }
        }
        mark(wake + 40, 15, walking)                                   // to campus
        for hour in 9...20 where Double.random(in: 0...1, using: &rng) < 0.6 {
            mark(hour * 60 - Int.random(in: 0...10, using: &rng), Int.random(in: 4...14, using: &rng), walking)
        }
        mark(14 * 60 + Int.random(in: 0...60, using: &rng), 40, quiet)  // study block
        if Double.random(in: 0...1, using: &rng) < 0.4 {
            mark(17 * 60 + 30 + Int.random(in: 0...40, using: &rng), Int.random(in: 25...40, using: &rng), running)
        }
        for m in wake..<sleep where type[m] == still && Double.random(in: 0...1, using: &rng) < 0.08 {
            type[m] = moving
        }

        let restingBase = 57 + Double.random(in: 0...5, using: &rng)
        var hr = restingBase + 8
        var out: [MinuteData] = []
        for m in 0..<1440 where type[m] != off {
            let start = dayStart.addingTimeInterval(Double(m) * 60)
            if start.addingTimeInterval(60) > now { break }
            let kind = type[m]
            let secs = Double.random(in: 0...1, using: &rng) < 0.05 ? Double.random(in: 25...55, using: &rng) : 60
            var d = MinuteData(start: start, isDemo: true)
            d.seconds = secs
            d.wornSeconds = secs

            let target: Double
            let trusted: Double
            switch kind {
            case quiet:
                target = restingBase + .random(in: -1.5...1.5, using: &rng)
                trusted = .random(in: 0.92...1, using: &rng)
                d.stillSeconds = secs
            case moving:
                target = restingBase + 20 + .random(in: -4...4, using: &rng)
                trusted = .random(in: 0.5...0.8, using: &rng)
                d.movingSeconds = secs * .random(in: 0.4...0.9, using: &rng)
                d.stillSeconds = secs - d.movingSeconds
            case walking:
                target = 96 + .random(in: -6...10, using: &rng)
                trusted = .random(in: 0.45...0.8, using: &rng)
                d.walkingSeconds = secs * .random(in: 0.7...1, using: &rng)
                d.stillSeconds = secs - d.walkingSeconds
                d.cadence = .random(in: 100...118, using: &rng)
            case running:
                target = 142 + .random(in: -6...18, using: &rng)
                trusted = .random(in: 0.25...0.6, using: &rng)
                d.runningSeconds = secs * .random(in: 0.85...1, using: &rng)
                d.walkingSeconds = secs - d.runningSeconds
                d.cadence = .random(in: 158...172, using: &rng)
            default:
                target = restingBase + 9 + .random(in: -3...3, using: &rng)
                trusted = .random(in: 0.85...1, using: &rng)
                d.stillSeconds = secs
            }
            hr += (target - hr) * 0.6
            d.hrSamples = Int(secs * 25 * trusted)
            d.hrAvg = hr
            let spread = kind == walking || kind == running ? 8.0 : 4.0
            d.hrMin = hr - .random(in: 1...spread, using: &rng)
            d.hrMax = hr + .random(in: 1...spread * 1.3, using: &rng)
            d.steps = Int(d.cadence * (d.walkingSeconds + d.runningSeconds) / 60)
            d.computeCalories(profile)
            out.append(d)
        }
        return out
    }
}

/// Small seeded random generator so demo history looks the same each time it's made.
struct SplitMix: RandomNumberGenerator {
    private var state: UInt64
    init(seed: UInt64) { state = seed }
    mutating func next() -> UInt64 {
        state &+= 0x9E37_79B9_7F4A_7C15
        var z = state
        z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
        z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
        return z ^ (z >> 31)
    }
}
