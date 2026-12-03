import Foundation

/// Every health formula the app uses, in one place.
///
/// Calories are split into two parts:
/// - **resting** (BMR, Mifflin–St Jeor), spread evenly over the day;
/// - **active**: energy above resting, counted per minute from heart rate
///   (Keytel) when the pulse is trustworthy and the wearer is moving, otherwise
///   from the activity the band reports (MET table).
enum Energy {
    // MARK: Resting

    /// Basal metabolic rate in kcal/day (Mifflin et al., 1990).
    ///
    ///     men:   10 W + 6.25 H − 5 A + 5
    ///     women: 10 W + 6.25 H − 5 A − 161
    ///
    /// W kg, H cm, A years. "Other" uses the midpoint of the two (−78).
    static func bmr(_ p: Profile) -> Double {
        let base = 10 * p.weightKg + 6.25 * p.heightCm - 5 * Double(p.age)
        switch p.sex {
        case .male: return base + 5
        case .female: return base - 161
        case .other: return base - 78
        }
    }

    static func bmrPerMinute(_ p: Profile) -> Double { bmr(p) / 1440 }

    // MARK: From heart rate

    /// Gross energy expenditure in kcal/min from heart rate
    /// (Keytel et al., 2005, J Sports Sci 23(3):289–297, no VO2max term):
    ///
    ///     men:   EE = (−55.0969 + 0.6309 HR + 0.1988 W + 0.2017 A) / 4.184
    ///     women: EE = (−20.4022 + 0.4472 HR − 0.1263 W + 0.0740 A) / 4.184
    ///
    /// The bracket is kJ/min. "Other" averages the two.
    /// Only meant for exercise heart rates, so callers use it while moving.
    static func keytelKcalPerMinute(hr: Double, _ p: Profile) -> Double {
        let w = p.weightKg, a = Double(p.age)
        let men = (-55.0969 + 0.6309 * hr + 0.1988 * w + 0.2017 * a) / 4.184
        let women = (-20.4022 + 0.4472 * hr - 0.1263 * w + 0.0740 * a) / 4.184
        switch p.sex {
        case .male: return max(0, men)
        case .female: return max(0, women)
        case .other: return max(0, (men + women) / 2)
        }
    }

    // MARK: From activity

    /// Metabolic equivalent for the band's activity class (values from the
    /// Compendium of Physical Activities, Ainsworth et al., 2011).
    /// Walking scales a little with cadence (steps/min).
    static func met(activity: Int, cadence: Double = 0) -> Double {
        switch activity {
        case 1: return 2.0                       // moving in place, fidgeting
        case 2:                                  // walking
            switch cadence {
            case ..<90: return 2.8               // slow
            case ..<110: return 3.5              // normal
            case ..<125: return 4.3              // brisk
            default: return 5.0
            }
        case 3: return cadence >= 165 ? 9.8 : 8.3 // running
        default: return 1.0                      // still
        }
    }

    /// Active kcal/min for a MET value: (MET − 1) × 3.5 mL/kg/min × W / 200.
    static func activeKcalPerMinute(met: Double, _ p: Profile) -> Double {
        max(0, met - 1) * 3.5 * p.weightKg / 200
    }

    // MARK: Heart-rate zones

    /// Age-predicted max heart rate (Tanaka et al., 2001): 208 − 0.7 × age.
    static func maxHR(age: Int) -> Double { 208 - 0.7 * Double(age) }

    /// Zone 1–5 by % of max HR (50–60, 60–70, 70–80, 80–90, 90+). Nil below 50 %.
    static func zone(hr: Double, age: Int) -> Int? {
        let pct = hr / maxHR(age: age)
        guard pct >= 0.5 else { return nil }
        return min(5, Int((pct - 0.5) / 0.1) + 1)
    }

    /// Lower bound of each zone in BPM, for chart labels.
    static func zoneFloor(_ zone: Int, age: Int) -> Int {
        Int((0.4 + 0.1 * Double(zone)) * maxHR(age: age))
    }

    // MARK: Resting heart rate

    /// Resting HR estimate: mean of the lowest 10 % of still-minute averages.
    /// Needs at least 5 still minutes with a good pulse, otherwise nil.
    static func restingHR(stillMinuteAverages values: [Double]) -> Double? {
        guard values.count >= 5 else { return nil }
        let lowest = values.sorted().prefix(max(3, values.count / 10))
        return lowest.reduce(0, +) / Double(lowest.count)
    }

    // MARK: Signal trust

    /// A heart-rate sample counts toward history only when the band is on skin,
    /// has a reading, and quality clears 35 at rest or 25 while moving.
    static func trusted(bpm: Double, quality: Int, moving: Bool, onSkin: Bool) -> Bool {
        bpm > 0 && onSkin && quality >= (moving ? 25 : 35)
    }
}
