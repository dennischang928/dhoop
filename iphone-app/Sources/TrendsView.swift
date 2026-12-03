import Charts
import SwiftUI

enum TrendMetric: String, Identifiable, Hashable {
    case heart, steps, calories, active, zones
    var id: String { rawValue }

    var title: String {
        switch self {
        case .heart: "Heart rate"
        case .steps: "Steps"
        case .calories: "Calories"
        case .active: "Active"
        case .zones: "Heart-rate zones"
        }
    }

    var symbol: String {
        switch self {
        case .heart: "heart.fill"
        case .steps: "shoeprints.fill"
        case .calories: "flame.fill"
        case .active: "bolt.heart.fill"
        case .zones: "chart.bar.doc.horizontal.fill"
        }
    }
}

/// Day / Week / Month history. Summary cards first, a tap opens the detail.
struct TrendsView: View {
    let history: History
    @State private var range: TrendRange
    @State private var anchor = Date.now
    @State private var report: TrendReport?
    @State private var filling = false
    // `-trendDetail heart` on the command line opens a detail page (for screenshots).
    @State private var path: [TrendMetric] =
        TrendMetric(rawValue: UserDefaults.standard.string(forKey: "trendDetail") ?? "").map { [$0] } ?? []
    @AppStorage(Key.demoMode) private var demoMode = false
    @AppStorage(Key.stepGoal) private var goal = 8000
    @AppStorage(Key.age) private var age = 20

    init(history: History) {
        self.history = history
        // `-trendRange week` on the command line picks the range (for screenshots).
        let start = TrendRange(rawValue: UserDefaults.standard.string(forKey: "trendRange") ?? "") ?? .day
        _range = State(initialValue: start)
    }

    private struct LoadKey: Hashable {
        let range: TrendRange, anchor: Date, revision: Int, demo: Bool, goal: Int, age: Int
    }

    var body: some View {
        NavigationStack(path: $path) {
            ScrollViewReader { proxy in
            ScrollView {
                VStack(spacing: 14) {
                    Picker("Range", selection: $range) {
                        ForEach(TrendRange.allCases) { Text($0.label).tag($0) }
                    }
                    .pickerStyle(.segmented)
                    .labelsHidden()
                    periodBar
                    content
                }
                .padding(16)
                .frame(maxWidth: 640)
                .frame(maxWidth: .infinity)
            }
            .task(id: report?.hasData) {
                // `-scrollTo zones` on the command line (for screenshots).
                guard report?.hasData == true, let target = UserDefaults.standard.string(forKey: "scrollTo") else { return }
                try? await Task.sleep(for: .seconds(0.5))
                proxy.scrollTo(target, anchor: .bottom)
            }
            }
            .background(Color.pageBackground)
            .navigationTitle("Trends")
            .toolbar {
                if demoMode {
                    ToolbarItem(placement: .primaryAction) { DemoBadge() }
                }
            }
            .navigationDestination(for: TrendMetric.self) { metric in
                if let report {
                    TrendDetail(metric: metric, report: report, goal: goal, age: age)
                }
            }
            .task(id: LoadKey(range: range, anchor: anchor, revision: history.revision,
                              demo: demoMode, goal: goal, age: age)) {
                let store = await history.store()
                let r = await store.report(range, containing: anchor, includeDemo: demoMode,
                                           profile: .current, now: .now)
                withAnimation(.easeInOut(duration: 0.25)) { report = r }
            }
        }
    }

    // MARK: Period

    private var interval: DateInterval { range.interval(endingOn: anchor) }

    private var isCurrent: Bool { interval.contains(.now) }

    private var periodTitle: String {
        let cal = Calendar.current
        switch range {
        case .day:
            if cal.isDateInToday(anchor) { return "Today" }
            if cal.isDateInYesterday(anchor) { return "Yesterday" }
            return anchor.formatted(.dateTime.weekday(.abbreviated).month(.abbreviated).day())
        case .week, .month:
            if isCurrent { return "Last \(range.days) days" }
            let end = interval.end.addingTimeInterval(-1)
            return "\(interval.start.formatted(.dateTime.month(.abbreviated).day())) – \(end.formatted(.dateTime.month(.abbreviated).day()))"
        }
    }

    private var periodBar: some View {
        HStack {
            Button("Earlier", systemImage: "chevron.left") { shift(-1) }
                .labelStyle(.iconOnly)
            Spacer()
            Text(periodTitle).font(.headline)
            Spacer()
            Button("Later", systemImage: "chevron.right") { shift(1) }
                .labelStyle(.iconOnly)
                .disabled(isCurrent)
        }
        .buttonStyle(.bordered)
        .buttonBorderShape(.circle)
    }

    private func shift(_ n: Int) {
        let next = Calendar.current.date(byAdding: .day, value: n * range.days, to: anchor) ?? anchor
        anchor = min(next, .now)
    }

    // MARK: Content

    @ViewBuilder private var content: some View {
        if let report, report.range == range {
            if report.hasData {
                summary(report)
            } else {
                ContentUnavailableView {
                    Label("Nothing here yet", systemImage: "chart.bar.xaxis")
                } description: {
                    Text("Wear the band. Each minute shows up here.")
                } actions: {
                    if demoMode {
                        Button {
                            filling = true
                            Task {
                                _ = await history.fillDemo(days: 35)
                                filling = false
                            }
                        } label: {
                            if filling { ProgressView() } else { Label("Fill with demo data", systemImage: "sparkles") }
                        }
                        .buttonStyle(.borderedProminent)
                        .disabled(filling)
                    }
                }
                .padding(.top, 40)
            }
        } else {
            ProgressView().padding(.top, 80)
        }
    }

    private func summary(_ r: TrendReport) -> some View {
        let t = r.total
        let perDay = r.range == .day ? "" : "a day"
        return VStack(spacing: 14) {
            SummaryCard(metric: .heart,
                        value: t.hrAvg.map { "\(Int($0.rounded()))" } ?? "--", unit: "avg bpm",
                        detail: t.resting.map { "Resting \(Int($0.rounded()))" }) {
                HeartChart(report: r, mini: true)
            }
            SummaryCard(metric: .steps,
                        value: Int(r.perDay(Double(t.steps))).formatted(), unit: r.range == .day ? "steps" : "steps a day",
                        detail: r.range == .day ? "Goal \(goal.formatted())" : "\(t.steps.formatted()) total") {
                StepsChart(report: r, goal: goal, mini: true)
            }
            HStack(alignment: .top, spacing: 14) {
                SummaryCard(metric: .calories,
                            value: Int(r.perDay(t.totalKcal)).formatted(), unit: "kcal \(perDay)",
                            detail: "\(Int(r.perDay(t.activeKcal)).formatted()) active") {
                    CaloriesChart(report: r, mini: true)
                }
                SummaryCard(metric: .active,
                            value: Int(r.perDay(t.activeMinutes)).formatted(), unit: "min \(perDay)",
                            detail: nil) {
                    ActiveChart(report: r, mini: true)
                }
            }
            .fixedSize(horizontal: false, vertical: true)
            SummaryCard(metric: .zones,
                        value: "\(Int(t.zoneMinutes.reduce(0, +).rounded()))", unit: "min in zones",
                        detail: nil) {
                ZonesChart(minutes: t.zoneMinutes, age: age, mini: true)
            }
            .id("zones")
            SourceLine(fromHeart: t.mostlyFromHeart)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.horizontal, 4)
        }
    }
}

/// A tappable trend tile: header, big number, small chart.
struct SummaryCard<Graph: View>: View {
    let metric: TrendMetric
    let value: String
    let unit: String
    let detail: String?
    @ViewBuilder var chart: Graph

    var body: some View {
        NavigationLink(value: metric) {
            Card {
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        CardHeader(title: metric.title, symbol: metric.symbol)
                        Image(systemName: "chevron.right").font(.caption.weight(.bold)).foregroundStyle(.tertiary)
                    }
                    HStack(alignment: .firstTextBaseline, spacing: 5) {
                        Text(value)
                            .font(.system(.title, design: .rounded).weight(.bold))
                            .monospacedDigit()
                            .lineLimit(1)
                            .minimumScaleFactor(0.7)
                        Text(unit).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                    }
                    if let detail {
                        Text(detail).font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer(minLength: 0)
                    chart
                        .frame(height: 70)
                        .allowsHitTesting(false)
                }
            }
        }
        .buttonStyle(.plain)
    }
}

// MARK: - Charts

private extension TrendReport {
    var unit: Calendar.Component { range.bucket }
    var domain: ClosedRange<Date> { interval.start...interval.end }
}

/// X axis labels that suit each range.
private struct TimeAxis: ViewModifier {
    let report: TrendReport
    let mini: Bool

    func body(content: Content) -> some View {
        if mini {
            content.chartXAxis(.hidden).chartYAxis(.hidden)
        } else {
            switch report.range {
            case .day:
                content.chartXAxis {
                    AxisMarks(values: .stride(by: .hour, count: 6)) { _ in
                        AxisGridLine()
                        AxisValueLabel(format: .dateTime.hour())
                    }
                }
            case .week:
                content.chartXAxis {
                    AxisMarks(values: .stride(by: .day)) { _ in
                        AxisValueLabel(format: .dateTime.weekday(.narrow), centered: true)
                    }
                }
            case .month:
                content.chartXAxis {
                    AxisMarks(values: .stride(by: .day, count: 7)) { _ in
                        AxisGridLine()
                        AxisValueLabel(format: .dateTime.day())
                    }
                }
            }
        }
    }
}

struct HeartChart: View {
    let report: TrendReport
    var mini = false
    var selected: Date? = nil

    var body: some View {
        Chart {
            ForEach(report.buckets.filter { $0.stats.hrAvg != nil }) { b in
                BarMark(x: .value("Time", b.start, unit: report.unit),
                        yStart: .value("Low", b.stats.hrMin ?? 0),
                        yEnd: .value("High", b.stats.hrMax ?? 0),
                        width: .ratio(report.range == .week ? 0.3 : 0.55))
                    .foregroundStyle(Color.orange.opacity(isSelected(b) ? 0.5 : 0.22))
                    .clipShape(Capsule())
                LineMark(x: .value("Time", b.start, unit: report.unit),
                         y: .value("Average", b.stats.hrAvg ?? 0))
                    .foregroundStyle(.orange)
                    .interpolationMethod(.monotone)
                PointMark(x: .value("Time", b.start, unit: report.unit),
                          y: .value("Average", b.stats.hrAvg ?? 0))
                    .foregroundStyle(.orange)
                    .symbolSize(mini ? 10 : 24)
            }
            if let resting = report.total.resting {
                RuleMark(y: .value("Resting", resting))
                    .lineStyle(StrokeStyle(lineWidth: 1, dash: [4, 3]))
                    .foregroundStyle(.secondary)
                    .annotation(position: .top, alignment: .leading) {
                        if !mini {
                            Text("Resting \(Int(resting.rounded()))").font(.caption2).foregroundStyle(.secondary)
                        }
                    }
            }
        }
        .chartXScale(domain: report.domain)
        .chartYScale(domain: .automatic(includesZero: false))
        .modifier(TimeAxis(report: report, mini: mini))
    }

    private func isSelected(_ b: TrendBucket) -> Bool {
        guard let selected else { return false }
        return selected >= b.start && selected < b.end
    }
}

struct StepsChart: View {
    let report: TrendReport
    let goal: Int
    var mini = false
    var selected: Date? = nil

    var body: some View {
        Chart {
            ForEach(report.buckets) { b in
                BarMark(x: .value("Time", b.start, unit: report.unit),
                        y: .value("Steps", b.stats.steps), width: .ratio(0.7))
                    .foregroundStyle(barStyle(b))
                    .clipShape(.rect(cornerRadius: 3))
            }
            if report.range != .day {
                RuleMark(y: .value("Goal", goal))
                    .lineStyle(StrokeStyle(lineWidth: 1.5, dash: [5, 3]))
                    .foregroundStyle(.primary.opacity(0.6))
                    .annotation(position: .top, alignment: .trailing) {
                        if !mini { Text("Goal").font(.caption2).foregroundStyle(.secondary) }
                    }
            }
        }
        .chartXScale(domain: report.domain)
        .modifier(TimeAxis(report: report, mini: mini))
    }

    private func barStyle(_ b: TrendBucket) -> Color {
        let hit = report.range != .day && b.stats.steps >= goal
        let picked = selected.map { $0 >= b.start && $0 < b.end } ?? false
        return Color.orange.opacity(hit || picked ? 1 : 0.6)
    }
}

struct CaloriesChart: View {
    let report: TrendReport
    var mini = false

    var body: some View {
        Chart {
            ForEach(report.buckets) { b in
                BarMark(x: .value("Time", b.start, unit: report.unit),
                        y: .value("kcal", b.stats.restingKcal), width: .ratio(0.7))
                    .foregroundStyle(by: .value("Kind", "Resting"))
                BarMark(x: .value("Time", b.start, unit: report.unit),
                        y: .value("kcal", b.stats.activeKcal), width: .ratio(0.7))
                    .foregroundStyle(by: .value("Kind", "Active"))
            }
        }
        .chartForegroundStyleScale(["Active": Color.orange, "Resting": Color.secondary.opacity(0.3)])
        .chartLegend(mini ? .hidden : .visible)
        .chartXScale(domain: report.domain)
        .modifier(TimeAxis(report: report, mini: mini))
    }
}

struct ActiveChart: View {
    let report: TrendReport
    var mini = false

    var body: some View {
        Chart(report.buckets) { b in
            BarMark(x: .value("Time", b.start, unit: report.unit),
                    y: .value("Minutes", b.stats.activeMinutes), width: .ratio(0.7))
                .foregroundStyle(Color.orange.gradient)
                .clipShape(.rect(cornerRadius: 3))
        }
        .chartXScale(domain: report.domain)
        .modifier(TimeAxis(report: report, mini: mini))
    }
}

struct ZonesChart: View {
    let minutes: [Double]
    let age: Int
    var mini = false

    var body: some View {
        if mini { strip } else { chart }
    }

    /// One bar split by zone, for the summary card.
    private var strip: some View {
        let total = max(1, minutes.reduce(0, +))
        return VStack(alignment: .leading, spacing: 8) {
            GeometryReader { geo in
                HStack(spacing: 2) {
                    ForEach(0..<5, id: \.self) { i in
                        if minutes[i] > 0 {
                            Rectangle()
                                .fill(zoneColor(i + 1))
                                .frame(width: max(2, (geo.size.width - 8) * minutes[i] / total))
                        }
                    }
                }
                .clipShape(.capsule)
            }
            .frame(height: 22)
            HStack(spacing: 0) {
                ForEach(0..<5, id: \.self) { i in
                    HStack(spacing: 4) {
                        Circle().fill(zoneColor(i + 1)).frame(width: 8)
                        Text("Z\(i + 1)").font(.caption2.weight(.semibold))
                        Text("\(Int(minutes[i].rounded()))").font(.caption2).foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity)
                }
            }
        }
        .frame(maxHeight: .infinity, alignment: .bottom)
    }

    private var chart: some View {
        Chart {
            ForEach(Array(minutes.enumerated()), id: \.offset) { i, m in
                BarMark(x: .value("Minutes", m), y: .value("Zone", "Z\(i + 1)"))
                    .foregroundStyle(zoneColor(i + 1))
                    .clipShape(.rect(cornerRadius: 3))
                    .annotation(position: .trailing) {
                        if !mini {
                            Text("\(Int(m.rounded())) min").font(.caption2).foregroundStyle(.secondary)
                        }
                    }
            }
        }
        .chartXAxis(mini ? .hidden : .automatic)
        .chartYAxis {
            AxisMarks { _ in AxisValueLabel() }
        }
    }
}

// MARK: - Detail

struct TrendDetail: View {
    let metric: TrendMetric
    let report: TrendReport
    let goal: Int
    let age: Int
    @State private var selected: Date?

    private var picked: TrendBucket? {
        guard let selected else { return nil }
        return report.buckets.first { selected >= $0.start && selected < $0.end }
    }

    var body: some View {
        ScrollView {
            VStack(spacing: 14) {
                Card {
                    VStack(alignment: .leading, spacing: 10) {
                        readout
                        chart
                            .frame(height: metric == .zones ? 220 : 260)
                    }
                }
                Card { stats }
                if let note {
                    Text(note)
                        .font(.caption)
                        .foregroundStyle(.secondary)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.horizontal, 4)
                }
            }
            .padding(16)
            .frame(maxWidth: 640)
            .frame(maxWidth: .infinity)
        }
        .background(Color.pageBackground)
        .navigationTitle(metric.title)
    }

    @ViewBuilder private var chart: some View {
        switch metric {
        case .heart: HeartChart(report: report, selected: selected).chartXSelection(value: $selected)
        case .steps: StepsChart(report: report, goal: goal, selected: selected).chartXSelection(value: $selected)
        case .calories: CaloriesChart(report: report).chartXSelection(value: $selected)
        case .active: ActiveChart(report: report).chartXSelection(value: $selected)
        case .zones: ZonesChart(minutes: report.total.zoneMinutes, age: age)
        }
    }

    /// The tapped bar's value, or "Tap a bar".
    @ViewBuilder private var readout: some View {
        if let b = picked {
            let when = report.range == .day
                ? b.start.formatted(.dateTime.hour())
                : b.start.formatted(.dateTime.weekday(.abbreviated).month(.abbreviated).day())
            HStack(alignment: .firstTextBaseline) {
                Text(value(for: b.stats)).font(.title2.weight(.bold)).monospacedDigit()
                Text(when).font(.subheadline).foregroundStyle(.secondary)
            }
        } else {
            Label(metric == .zones ? "Minutes in each zone" : "Tap a bar", systemImage: metric == .zones ? metric.symbol : "hand.tap")
                .font(.subheadline)
                .foregroundStyle(.secondary)
        }
    }

    private func value(for s: PeriodStats) -> String {
        switch metric {
        case .heart:
            guard let avg = s.hrAvg else { return "No data" }
            return "\(Int(avg.rounded())) bpm  (\(Int(s.hrMin ?? 0))–\(Int(s.hrMax ?? 0)))"
        case .steps: return "\(s.steps.formatted()) steps"
        case .calories: return "\(Int(s.totalKcal).formatted()) kcal · \(Int(s.activeKcal)) active"
        case .active: return "\(Int(s.activeMinutes.rounded())) min"
        case .zones: return ""
        }
    }

    @ViewBuilder private var stats: some View {
        let t = report.total
        VStack(spacing: 10) {
            switch metric {
            case .heart:
                row("Average", t.hrAvg.map { "\(Int($0.rounded())) bpm" })
                row("Resting", t.resting.map { "\(Int($0.rounded())) bpm" })
                row("Lowest", t.hrMin.map { "\(Int($0)) bpm" })
                row("Highest", t.hrMax.map { "\(Int($0)) bpm" })
            case .steps:
                row("Total", t.steps.formatted())
                if report.range != .day {
                    row("Per day", Int(report.perDay(Double(t.steps))).formatted())
                    row("Goal days", "\(report.buckets.filter { $0.stats.steps >= goal }.count)")
                }
            case .calories:
                row("Total", "\(Int(t.totalKcal).formatted()) kcal")
                row("Active", "\(Int(t.activeKcal).formatted()) kcal")
                row("Resting", "\(Int(t.restingKcal).formatted()) kcal")
                row("From heart rate", t.activeKcal > 0 ? "\(Int(100 * t.heartKcal / t.activeKcal))%" : nil)
            case .active:
                row("Total", "\(Int(t.activeMinutes.rounded())) min")
                if report.range != .day {
                    row("Per day", "\(Int(report.perDay(t.activeMinutes).rounded())) min")
                }
            case .zones:
                ForEach(1...5, id: \.self) { z in
                    HStack {
                        Circle().fill(zoneColor(z)).frame(width: 10)
                        Text("Zone \(z)")
                        Text("\(Energy.zoneFloor(z, age: age))+ bpm").foregroundStyle(.secondary)
                        Spacer()
                        Text("\(Int(t.zoneMinutes[z - 1].rounded())) min").monospacedDigit().fontWeight(.semibold)
                    }
                    .font(.subheadline)
                }
            }
        }
    }

    private func row(_ title: String, _ value: String?) -> some View {
        HStack {
            Text(title).foregroundStyle(.secondary)
            Spacer()
            Text(value ?? "--").fontWeight(.semibold).monospacedDigit()
        }
        .font(.subheadline)
    }

    private var note: String? {
        switch metric {
        case .heart: "Only readings with a good signal count. Resting is your calmest still minutes."
        case .calories: "Resting from Mifflin–St Jeor. Active from heart rate while moving (Keytel), otherwise from steps."
        case .zones: "Max heart rate \(Int(Energy.maxHR(age: age))) bpm (208 − 0.7 × age)."
        default: nil
        }
    }
}
