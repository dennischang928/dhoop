import Foundation

enum Sex: String, CaseIterable, Identifiable, Sendable {
    case female, male, other
    var id: String { rawValue }
    var label: String {
        switch self {
        case .female: "Female"
        case .male: "Male"
        case .other: "Other"
        }
    }
}

enum Units: String, CaseIterable, Identifiable {
    case metric, imperial
    var id: String { rawValue }
    var label: String { self == .metric ? "kg · cm" : "lb · in" }
}

enum Wrist: String, CaseIterable, Identifiable {
    case left, right
    var id: String { rawValue }
}

/// UserDefaults keys. Views read them with @AppStorage.
enum Key {
    static let hasOnboarded = "hasOnboarded"
    static let bandName = "bandName"
    static let weightKg = "weightKg"
    static let heightCm = "heightCm"
    static let age = "age"
    static let sex = "sex"
    static let units = "units"
    static let wrist = "wrist"
    static let stepGoal = "stepGoal"
    static let demoMode = "demoMode"
    static let mount = "mount"
    static let neutralPitch = "neutralPitch"
    static let neutralRoll = "neutralRoll"
    static let hasNeutral = "hasNeutral"

    /// Defaults for first launch. Demo mode starts on in the Simulator, which has no Bluetooth.
    static func registerDefaults() {
        #if targetEnvironment(simulator)
        let demo = true
        #else
        let demo = false
        #endif
        UserDefaults.standard.register(defaults: [
            bandName: "Dhoop",
            weightKg: 70.0,
            heightCm: 170.0,
            age: 20,
            sex: Sex.other.rawValue,
            units: Units.metric.rawValue,
            wrist: Wrist.left.rawValue,
            stepGoal: 8000,
            demoMode: demo,
            mount: 0,
        ])
    }
}

/// Body data used for calories and heart-rate zones. Stays on the device.
struct Profile: Sendable {
    var weightKg: Double
    var heightCm: Double
    var age: Int
    var sex: Sex

    static var current: Profile {
        let d = UserDefaults.standard
        return Profile(weightKg: d.double(forKey: Key.weightKg),
                       heightCm: d.double(forKey: Key.heightCm),
                       age: d.integer(forKey: Key.age),
                       sex: Sex(rawValue: d.string(forKey: Key.sex) ?? "") ?? .other)
    }
}
