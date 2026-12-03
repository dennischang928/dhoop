import CoreTransferable
import Foundation
import Observation
import SwiftData
import UniformTypeIdentifiers

// MARK: - Stored minute

enum KcalSource: Int, Sendable {
    case none = 0, heart = 1, motion = 2
}

/// One minute of history. The 25 Hz stream is boiled down to this, so a month
/// of wear is about 25,000 rows. Raw samples only go to CSV recordings.
@Model
final class MinuteRecord {
    var start: Date               // start of the minute
    var seconds: Double           // seconds of data received in this minute
    var wornSeconds: Double       // ... of which the sensor touched skin
    var hrSamples: Int            // samples with a trusted pulse (see Energy.trusted)
    var hrAvg: Double             // over trusted samples only; 0 if none
    var hrMin: Double
    var hrMax: Double
    var steps: Int
    var stillSeconds: Double
    var movingSeconds: Double
    var walkingSeconds: Double
    var runningSeconds: Double
    var cadence: Double           // average steps/min while walking or running
    var activeKcal: Double        // energy above resting, see Energy
    var kcalSource: Int           // KcalSource
    var isDemo: Bool              // written by Demo mode; hidden when Demo is off

    init(_ m: MinuteData) {
        start = m.start; seconds = m.seconds; wornSeconds = m.wornSeconds
        hrSamples = m.hrSamples; hrAvg = m.hrAvg; hrMin = m.hrMin; hrMax = m.hrMax
        steps = m.steps
        stillSeconds = m.stillSeconds; movingSeconds = m.movingSeconds
        walkingSeconds = m.walkingSeconds; runningSeconds = m.runningSeconds
        cadence = m.cadence; activeKcal = m.activeKcal; kcalSource = m.kcalSource.rawValue
        isDemo = m.isDemo
    }

    var data: MinuteData {
        MinuteData(start: start, seconds: seconds, wornSeconds: wornSeconds,
                   hrSamples: hrSamples, hrAvg: hrAvg, hrMin: hrMin, hrMax: hrMax, steps: steps,
                   stillSeconds: stillSeconds, movingSeconds: movingSeconds,
                   walkingSeconds: walkingSeconds, runningSeconds: runningSeconds,
                   cadence: cadence, activeKcal: activeKcal,
                   kcalSource: KcalSource(rawValue: kcalSource) ?? .none, isDemo: isDemo)
    }
}

/// Plain copy of a minute, safe to pass between threads.
struct MinuteData: Sendable {
    var start: Date
    var seconds = 0.0, wornSeconds = 0.0
    var hrSamples = 0
    var hrAvg = 0.0, hrMin = 0.0, hrMax = 0.0
    var steps = 0
    var stillSeconds = 0.0, movingSeconds = 0.0, walkingSeconds = 0.0, runningSeconds = 0.0
    var cadence = 0.0
    var activeKcal = 0.0
    var kcalSource = KcalSource.none
    var isDemo = false

    var activeSeconds: Double { movingSeconds + walkingSeconds + runningSeconds }
    /// At least 10 s of trusted pulse.
    var hasHeartRate: Bool { hrSamples >= 250 }
    /// Sat still nearly the whole minute with a good pulse: a resting-HR candidate.
    var isRestingMinute: Bool {
        seconds >= 40 && stillSeconds >= 0.9 * seconds && hrSamples >= 500
    }

    /// Fills in activeKcal and kcalSource.
    ///
    /// Heart rate (Keytel minus resting) when there are 10 s of trusted pulse
    /// and at least 20 s of movement; otherwise the activity MET table.
    mutating func computeCalories(_ p: Profile) {
        if hasHeartRate && activeSeconds >= 20 {
            let net = Energy.keytelKcalPerMinute(hr: hrAvg, p) - Energy.bmrPerMinute(p)
            activeKcal = max(0, net) * seconds / 60
            kcalSource = .heart
        } else {
            let perMin = Energy.activeKcalPerMinute(met: Energy.met(activity: 1), p) * movingSeconds
                + Energy.activeKcalPerMinute(met: Energy.met(activity: 2, cadence: cadence), p) * walkingSeconds
                + Energy.activeKcalPerMinute(met: Energy.met(activity: 3, cadence: cadence), p) * runningSeconds
            activeKcal = perMin / 60
            kcalSource = activeSeconds > 0 ? .motion : .none
        }
    }
}

// MARK: - Live aggregation

/// Collects the samples of the current minute.
struct MinuteAccumulator {
    let start: Date
    let isDemo: Bool
    private(set) var samples = 0
    private var worn = 0, hrN = 0
    private var hrSum = 0.0, hrMin = Double.infinity, hrMax = 0.0
    private(set) var steps = 0
    private var act = [0, 0, 0, 0]
    private var cadenceSum = 0.0, cadenceN = 0

    init(start: Date, isDemo: Bool) {
        self.start = start
        self.isDemo = isDemo
    }

    mutating func add(_ s: Sample, steps newSteps: Int) {
        samples += 1
        if s.onSkin { worn += 1 }
        if Energy.trusted(bpm: s.bpm, quality: s.quality, moving: s.moving, onSkin: s.onSkin) {
            hrN += 1
            hrSum += s.bpm
            hrMin = min(hrMin, s.bpm)
            hrMax = max(hrMax, s.bpm)
        }
        steps += max(0, newSteps)
        act[min(3, max(0, s.activity))] += 1
        if s.activity >= 2 && s.cadence > 0 {
            cadenceSum += Double(s.cadence)
            cadenceN += 1
        }
    }

    func data(_ p: Profile) -> MinuteData {
        let hz = 25.0
        var m = MinuteData(start: start, isDemo: isDemo)
        m.seconds = Double(samples) / hz
        m.wornSeconds = Double(worn) / hz
        m.hrSamples = hrN
        if hrN > 0 {
            m.hrAvg = hrSum / Double(hrN)
            m.hrMin = hrMin
            m.hrMax = hrMax
        }
        m.steps = steps
        m.stillSeconds = Double(act[0]) / hz
        m.movingSeconds = Double(act[1]) / hz
        m.walkingSeconds = Double(act[2]) / hz
        m.runningSeconds = Double(act[3]) / hz
        m.cadence = cadenceN > 0 ? cadenceSum / Double(cadenceN) : 0
        m.computeCalories(p)
        return m
    }
}

// MARK: - Statistics

/// Totals for any span of minutes (an hour, a day, a week...).
struct PeriodStats: Sendable {
    var steps = 0
    var activeKcal = 0.0
    var heartKcal = 0.0          // part of activeKcal that came from heart rate
    var restingKcal = 0.0        // BMR share, filled in by the caller
    var activeMinutes = 0.0
    var wornMinutes = 0.0
    var hrAvg: Double?
    var hrMin: Double?
    var hrMax: Double?
    var resting: Double?
    var zoneMinutes = [Double](repeating: 0, count: 5)

    var totalKcal: Double { activeKcal + restingKcal }
    var hasData: Bool { wornMinutes > 0 || steps > 0 }
    var mostlyFromHeart: Bool { activeKcal > 0 && heartKcal >= activeKcal / 2 }

    init() {}

    init(_ minutes: [MinuteData], age: Int) {
        var hrWeighted = 0.0, hrN = 0
        var still: [Double] = []
        for m in minutes {
            steps += m.steps
            activeKcal += m.activeKcal
            if m.kcalSource == .heart { heartKcal += m.activeKcal }
            activeMinutes += m.activeSeconds / 60
            wornMinutes += m.wornSeconds / 60
            if m.hrSamples > 0 {
                hrWeighted += m.hrAvg * Double(m.hrSamples)
                hrN += m.hrSamples
                hrMin = min(hrMin ?? .infinity, m.hrMin)
                hrMax = max(hrMax ?? 0, m.hrMax)
            }
            if m.hasHeartRate, let z = Energy.zone(hr: m.hrAvg, age: age) {
                zoneMinutes[z - 1] += m.seconds / 60
            }
            if m.isRestingMinute { still.append(m.hrAvg) }
        }
        if hrN > 0 { hrAvg = hrWeighted / Double(hrN) }
        resting = Energy.restingHR(stillMinuteAverages: still)
    }
}

enum TrendRange: String, CaseIterable, Identifiable, Sendable {
    case day, week, month
    var id: String { rawValue }
    var label: String { rawValue.capitalized }

    /// Days shown: one calendar day, or the last 7 / 30 days ending on the anchor day.
    var days: Int {
        switch self {
        case .day: 1
        case .week: 7
        case .month: 30
        }
    }

    func interval(endingOn anchor: Date, calendar cal: Calendar = .current) -> DateInterval {
        let end = cal.date(byAdding: .day, value: 1, to: cal.startOfDay(for: anchor)) ?? anchor
        let start = cal.date(byAdding: .day, value: -days, to: end) ?? anchor
        return DateInterval(start: start, end: end)
    }

    /// Each chart bar: an hour in Day, a day in Week and Month.
    var bucket: Calendar.Component { self == .day ? .hour : .day }
}

struct TrendBucket: Identifiable, Sendable {
    let start: Date
    let end: Date
    let stats: PeriodStats
    var id: Date { start }
}

struct TrendReport: Sendable {
    var range: TrendRange
    var interval: DateInterval
    var buckets: [TrendBucket] = []
    var total = PeriodStats()
    var daysWithData = 0

    var hasData: Bool { total.hasData }
    /// Per-day average for Week/Month, the total for Day.
    func perDay(_ value: Double) -> Double {
        range == .day ? value : value / Double(max(1, daysWithData))
    }
}

// MARK: - Store (background)

/// All SwiftData reads and writes, off the main thread.
@ModelActor
actor HistoryStore {
    func insert(_ m: MinuteData) {
        modelContext.insert(MinuteRecord(m))
        try? modelContext.save()
    }

    func minutes(_ interval: DateInterval, includeDemo: Bool) -> [MinuteData] {
        let from = interval.start, to = interval.end
        var d = FetchDescriptor<MinuteRecord>(
            predicate: #Predicate { $0.start >= from && $0.start < to && (includeDemo || !$0.isDemo) },
            sortBy: [SortDescriptor(\.start)])
        d.includePendingChanges = false
        return ((try? modelContext.fetch(d)) ?? []).map(\.data)
    }

    /// Stats from the start of today until now.
    func today(includeDemo: Bool, profile: Profile, now: Date) -> PeriodStats {
        let cal = Calendar.current
        let start = cal.startOfDay(for: now)
        var s = PeriodStats(minutes(DateInterval(start: start, end: now.addingTimeInterval(1)), includeDemo: includeDemo),
                            age: profile.age)
        s.restingKcal = Energy.bmr(profile) * now.timeIntervalSince(start) / 86400
        return s
    }

    func report(_ range: TrendRange, containing anchor: Date, includeDemo: Bool,
                profile: Profile, now: Date) -> TrendReport {
        let cal = Calendar.current
        let interval = range.interval(endingOn: anchor, calendar: cal)
        let all = minutes(interval, includeDemo: includeDemo)
        var report = TrendReport(range: range, interval: interval)
        let bmr = Energy.bmr(profile)

        // Which days have any data: only those get a resting (BMR) share.
        var dataDays = Set<Date>()
        for m in all where m.seconds > 0 { dataDays.insert(cal.startOfDay(for: m.start)) }
        report.daysWithData = dataDays.count

        var i = 0
        var start = interval.start
        while start < interval.end {
            let end = min(cal.date(byAdding: range.bucket, value: 1, to: start) ?? interval.end, interval.end)
            var slice: [MinuteData] = []
            while i < all.count && all[i].start < end {
                if all[i].start >= start { slice.append(all[i]) }
                i += 1
            }
            var stats = PeriodStats(slice, age: profile.age)
            if dataDays.contains(cal.startOfDay(for: start)) {
                let elapsed = max(0, min(end, now).timeIntervalSince(start))
                stats.restingKcal = bmr * elapsed / 86400
            }
            report.buckets.append(TrendBucket(start: start, end: end, stats: stats))
            start = end
        }

        var total = PeriodStats(all, age: profile.age)
        total.restingKcal = report.buckets.reduce(0) { $0 + $1.stats.restingKcal }
        if range != .day {
            // Resting HR over several days: average of each day's own estimate.
            let daily = report.buckets.compactMap(\.stats.resting)
            total.resting = daily.isEmpty ? nil : daily.reduce(0, +) / Double(daily.count)
        }
        report.total = total
        return report
    }

    func count(demo: Bool) -> Int {
        let d = FetchDescriptor<MinuteRecord>(predicate: #Predicate { $0.isDemo == demo })
        return (try? modelContext.fetchCount(d)) ?? 0
    }

    func deleteDemo() {
        try? modelContext.delete(model: MinuteRecord.self, where: #Predicate { $0.isDemo })
        try? modelContext.save()
    }

    /// Replaces demo history with `days` days of made-up minutes ending now.
    func fillDemo(days: Int, profile: Profile, now: Date) -> Int {
        deleteDemo()
        let minutes = DemoHistory.minutes(days: days, until: now, profile: profile)
        for (n, m) in minutes.enumerated() {
            modelContext.insert(MinuteRecord(m))
            if n % 2000 == 1999 { try? modelContext.save() }
        }
        try? modelContext.save()
        return minutes.count
    }

    /// Writes every stored minute to a CSV file and returns its URL.
    func exportCSV(includeDemo: Bool) throws -> URL {
        let d = FetchDescriptor<MinuteRecord>(
            predicate: #Predicate { includeDemo || !$0.isDemo },
            sortBy: [SortDescriptor(\.start)])
        let rows = try modelContext.fetch(d)
        let iso = Date.ISO8601FormatStyle()
        var text = "minute_start,seconds,worn_s,hr_avg,hr_min,hr_max,hr_samples,steps,"
            + "still_s,moving_s,walking_s,running_s,cadence,active_kcal,kcal_source,demo\n"
        func f(_ v: Double) -> String { String(format: "%.1f", v) }
        for r in rows {
            let source = ["none", "heart", "motion"][min(2, max(0, r.kcalSource))]
            text += [r.start.formatted(iso), f(r.seconds), f(r.wornSeconds),
                     f(r.hrAvg), f(r.hrMin), f(r.hrMax), "\(r.hrSamples)", "\(r.steps)",
                     f(r.stillSeconds), f(r.movingSeconds), f(r.walkingSeconds), f(r.runningSeconds),
                     f(r.cadence), String(format: "%.2f", r.activeKcal), source, r.isDemo ? "1" : "0"]
                .joined(separator: ",") + "\n"
        }
        let day = Date.now.formatted(.iso8601.year().month().day())
        let url = URL.temporaryDirectory.appending(path: "Dhoop-history-\(day).csv")
        try Data(text.utf8).write(to: url)
        return url
    }
}

// MARK: - Main-thread front end

/// Turns the live stream into minute records and keeps today's totals ready for the dashboard.
@Observable
final class History {
    let container: ModelContainer
    private(set) var today = PeriodStats()
    private(set) var partial: MinuteAccumulator?
    /// Goes up whenever stored data changes, so open charts reload.
    private(set) var revision = 0

    @ObservationIgnored private lazy var storeTask: Task<HistoryStore, Never> = {
        let container = self.container
        // Created off the main thread so its work runs in the background.
        return Task.detached { HistoryStore(modelContainer: container) }
    }()

    init(container: ModelContainer) {
        self.container = container
    }

    func store() async -> HistoryStore { await storeTask.value }

    var includeDemo: Bool { UserDefaults.standard.bool(forKey: Key.demoMode) }

    // MARK: Live

    func ingest(_ s: Sample) {
        let now = Date.now
        let minute = Calendar.current.dateInterval(of: .minute, for: now)?.start ?? now
        if let p = partial, p.start != minute || p.isDemo != s.demo {
            finish(p)
            partial = nil
        }
        if partial == nil { partial = MinuteAccumulator(start: minute, isDemo: s.demo) }
        partial?.add(s, steps: stepDelta(board: s.boardSteps, demo: s.demo))
    }

    /// Saves the minute in progress (app going to the background, band disconnected).
    func flush() {
        if let p = partial { finish(p) }
        partial = nil
    }

    private func finish(_ p: MinuteAccumulator) {
        guard p.samples > 0 else { return }
        let data = p.data(.current)
        Task {
            await store().insert(data)
            await refresh()
        }
    }

    /// The board's step counter runs from power-on. History adds only new steps,
    /// remembering the last count across launches so steps aren't counted twice.
    /// A smaller count means the board restarted, so all of it is new.
    private func stepDelta(board: Int, demo: Bool) -> Int {
        let key = demo ? "historyBoardSteps.demo" : "historyBoardSteps"
        let last = UserDefaults.standard.object(forKey: key) as? Int
        guard board != last else { return 0 }
        UserDefaults.standard.set(board, forKey: key)
        guard let last else { return board }
        return board >= last ? board - last : board
    }

    // MARK: Today

    func refresh() async {
        let stats = await store().today(includeDemo: includeDemo, profile: .current, now: .now)
        today = stats
        revision += 1
    }

    /// Today's numbers including the minute in progress.
    var todaySteps: Int { today.steps + (partialCounts ? partial?.steps ?? 0 : 0) }

    var todayActiveKcal: Double {
        today.activeKcal + (partialCounts ? partial?.data(.current).activeKcal ?? 0 : 0)
    }

    var todayTotalKcal: Double {
        let start = Calendar.current.startOfDay(for: .now)
        return todayActiveKcal + Energy.bmr(.current) * Date.now.timeIntervalSince(start) / 86400
    }

    private var partialCounts: Bool {
        guard let partial else { return false }
        return includeDemo || !partial.isDemo
    }

    // MARK: Demo

    func fillDemo(days: Int) async -> Int {
        let n = await store().fillDemo(days: days, profile: .current, now: .now)
        await refresh()
        return n
    }

    func clearDemo() async {
        await store().deleteDemo()
        UserDefaults.standard.removeObject(forKey: "historyBoardSteps.demo")
        await refresh()
    }
}

/// History as a CSV file for ShareLink. The file is made only when shared.
struct HistoryCSV: Transferable {
    let history: History

    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(exportedContentType: .commaSeparatedText) { item in
            let url = try await item.history.store().exportCSV(includeDemo: item.history.includeDemo)
            return SentTransferredFile(url)
        }
    }
}
