import SwiftUI

/// First-launch setup: welcome → name → profile → how to wear → pair → done.
/// Skippable at any step, and Settings can run it again.
struct OnboardingView: View {
    let link: SensorLink
    var onFinish: () -> Void

    enum Step: Int, CaseIterable {
        case welcome, name, profile, wear, pair, done
    }

    @State private var step: Step
    @State private var forward = true
    @AppStorage(Key.bandName) private var bandName = "Dhoop"

    init(link: SensorLink, onFinish: @escaping () -> Void) {
        self.link = link
        self.onFinish = onFinish
        // `-onboardingStep 3` on the command line opens a given step (for screenshots).
        _step = State(initialValue: Step(rawValue: UserDefaults.standard.integer(forKey: "onboardingStep")) ?? .welcome)
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 0) {
                topBar
                GeometryReader { proxy in
                    ScrollView {
                        page
                            .frame(maxWidth: 520)
                            .padding(.horizontal, 24)
                            .padding(.vertical, 12)
                            .frame(maxWidth: .infinity, minHeight: proxy.size.height)
                    }
                    .scrollBounceBehavior(.basedOnSize)
                    .scrollDismissesKeyboard(.interactively)
                    .id(step)
                    .transition(.asymmetric(
                        insertion: .move(edge: forward ? .trailing : .leading).combined(with: .opacity),
                        removal: .move(edge: forward ? .leading : .trailing).combined(with: .opacity)))
                }
                .frame(maxHeight: .infinity)
                Button(action: next) {
                    Text(primaryTitle)
                        .font(.headline)
                        .frame(maxWidth: 480)
                        .padding(.vertical, 6)
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)
                .padding(.horizontal, 24)
                .padding(.bottom, 16)
            }
            .background(Color.pageBackground)
            #if os(iOS)
            .toolbar(.hidden, for: .navigationBar)
            #endif
        }
    }

    private var topBar: some View {
        HStack {
            Button {
                go(to: Step(rawValue: step.rawValue - 1))
            } label: {
                Image(systemName: "chevron.left")
                    .font(.title3.weight(.semibold))
                    .frame(width: 44, height: 44)
            }
            .opacity(step == .welcome ? 0 : 1)
            .disabled(step == .welcome)
            .accessibilityLabel("Back")
            Spacer()
            ProgressDots(count: Step.allCases.count, current: step.rawValue)
            Spacer()
            Button("Skip", action: onFinish)
                .opacity(step == .done ? 0 : 1)
                .disabled(step == .done)
                .frame(width: 44, height: 44)
        }
        .buttonStyle(.borderless)
        .padding(.horizontal, 12)
        .padding(.top, 8)
    }

    private var primaryTitle: String {
        switch step {
        case .welcome: "Get started"
        case .pair: link.state == .connected ? "Next" : "Later"
        case .done: "Start"
        default: "Next"
        }
    }

    private func next() {
        if step == .done { onFinish() } else { go(to: Step(rawValue: step.rawValue + 1)) }
    }

    private func go(to target: Step?) {
        guard let target else { return }
        forward = target.rawValue > step.rawValue
        withAnimation(.spring(duration: 0.45)) { step = target }
    }

    @ViewBuilder private var page: some View {
        switch step {
        case .welcome: WelcomePage()
        case .name: NamePage(name: $bandName)
        case .profile:
            VStack(spacing: 20) {
                PageTitle(symbol: "flame.fill", title: "About you", caption: "For calories. Stays on this phone.")
                ProfileFields()
            }
        case .wear:
            VStack(spacing: 20) {
                Text("How to wear it").font(.title2.bold())
                WearGuide()
            }
        case .pair:
            VStack(spacing: 8) {
                Text("Connect").font(.title2.bold())
                PairView(link: link)
            }
        case .done: DonePage(name: bandName)
        }
    }
}

// MARK: - Pages

private struct PageTitle: View {
    let symbol: String
    let title: String
    let caption: String

    var body: some View {
        VStack(spacing: 8) {
            Image(systemName: symbol)
                .font(.system(size: 44))
                .foregroundStyle(.orange)
                .symbolEffect(.bounce, value: title)
                .frame(height: 56)
            Text(title).font(.title2.bold())
            Text(caption).font(.subheadline).foregroundStyle(.secondary)
        }
    }
}

private struct WelcomePage: View {
    private let features: [(String, String)] = [
        ("heart.fill", "Heart"), ("figure.walk", "Steps"), ("flame.fill", "Calories"), ("gyroscope", "Motion"),
    ]

    var body: some View {
        VStack(spacing: 28) {
            ZStack {
                Circle().fill(Color.orange.opacity(0.12)).frame(width: 250)
                Circle().fill(Color.orange.opacity(0.08)).frame(width: 190)
                BandGlyph(size: 120)
                Image(systemName: "heart.fill")
                    .font(.system(size: 34))
                    .foregroundStyle(.white)
                    .symbolEffect(.pulse)
            }
            .padding(.top, 24)
            VStack(spacing: 6) {
                Text("Dhoop").font(.largeTitle.bold())
                Text("Pulse, steps and motion from your band.")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .multilineTextAlignment(.center)
            }
            HStack(spacing: 0) {
                ForEach(features, id: \.1) { symbol, label in
                    VStack(spacing: 8) {
                        Image(systemName: symbol)
                            .font(.title3)
                            .foregroundStyle(.orange)
                            .frame(width: 52, height: 52)
                            .background(Color.orange.opacity(0.12), in: .circle)
                        Text(label).font(.caption.weight(.medium))
                    }
                    .frame(maxWidth: .infinity)
                }
            }
        }
    }
}

private struct NamePage: View {
    @Binding var name: String
    @FocusState private var focused: Bool

    var body: some View {
        VStack(spacing: 24) {
            VStack(spacing: -6) {
                BandGlyph(size: 110)
                Text(name.isEmpty ? "Dhoop" : name)
                    .font(.headline)
                    .lineLimit(1)
                    .padding(.horizontal, 14)
                    .padding(.vertical, 6)
                    .background(Color.cardBackground, in: .capsule)
                    .shadow(color: .black.opacity(0.08), radius: 4, y: 2)
                    .contentTransition(.interpolate)
            }
            .padding(.top, 24)
            Text("Name your band").font(.title2.bold())
            TextField("Dhoop", text: $name)
                .font(.title3.weight(.semibold))
                .multilineTextAlignment(.center)
                .textFieldStyle(.plain)
                .padding(.vertical, 14)
                .background(Color.cardBackground, in: .rect(cornerRadius: 14))
                .focused($focused)
                .submitLabel(.done)
                .onSubmit { focused = false }
            Label("Bluetooth still sees “Dhoop”", systemImage: "antenna.radiowaves.left.and.right")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }
}

private struct DonePage: View {
    let name: String
    @State private var shown = false

    var body: some View {
        VStack(spacing: 20) {
            Image(systemName: "checkmark.circle.fill")
                .font(.system(size: 96))
                .symbolRenderingMode(.palette)
                .foregroundStyle(.white, .orange)
                .symbolEffect(.bounce, value: shown)
            Text("\(name.isEmpty ? "Dhoop" : name) is ready").font(.title2.bold())
            HStack(spacing: 32) {
                hint("heart.text.square.fill", "Now")
                hint("chart.bar.fill", "Trends")
                hint("gearshape.fill", "Settings")
            }
            .padding(.top, 8)
        }
        .onAppear { shown = true }
    }

    private func hint(_ symbol: String, _ label: String) -> some View {
        VStack(spacing: 6) {
            Image(systemName: symbol).font(.title2).foregroundStyle(.orange).frame(height: 32)
            Text(label).font(.caption).foregroundStyle(.secondary)
        }
    }
}

// MARK: - Profile fields

/// Weight, height, age, sex and units. Stored in kg and cm whatever the units.
struct ProfileFields: View {
    @AppStorage(Key.units) private var units = Units.metric
    @AppStorage(Key.weightKg) private var weightKg = 70.0
    @AppStorage(Key.heightCm) private var heightCm = 170.0
    @AppStorage(Key.age) private var age = 20
    @AppStorage(Key.sex) private var sex = Sex.other
    @FocusState private var focus: Field?

    private enum Field { case weight, height }

    private var weight: Binding<Double> {
        Binding(get: { units == .metric ? weightKg : (weightKg * 2.20462).rounded() },
                set: { weightKg = min(300, max(25, units == .metric ? $0 : $0 / 2.20462)) })
    }

    private var height: Binding<Double> {
        Binding(get: { units == .metric ? heightCm.rounded() : (heightCm / 2.54).rounded() },
                set: { heightCm = min(240, max(100, units == .metric ? $0 : $0 * 2.54)) })
    }

    var body: some View {
        VStack(spacing: 0) {
            Picker("Units", selection: $units) {
                ForEach(Units.allCases) { Text($0.label).tag($0) }
            }
            .pickerStyle(.segmented)
            .labelsHidden()
            .padding(.bottom, 12)

            row("scalemass.fill", "Weight") {
                number(weight, unit: units == .metric ? "kg" : "lb", field: .weight)
            }
            Divider().padding(.leading, 44)
            row("ruler.fill", "Height") {
                number(height, unit: units == .metric ? "cm" : "in", field: .height)
            }
            Divider().padding(.leading, 44)
            row("birthday.cake.fill", "Age") {
                Stepper(value: $age, in: 10...100) {
                    Text("\(age)").monospacedDigit().font(.body.weight(.semibold))
                }
                .fixedSize()
            }
            Divider().padding(.leading, 44)
            row("person.fill", "Sex") {
                Picker("Sex", selection: $sex) {
                    ForEach(Sex.allCases) { Text($0.label).tag($0) }
                }
                .pickerStyle(.segmented)
                .labelsHidden()
                .frame(maxWidth: 220)
            }
        }
        .padding(16)
        .background(Color.cardBackground, in: .rect(cornerRadius: 18))
        #if os(iOS)
        .toolbar {
            ToolbarItemGroup(placement: .keyboard) {
                Spacer()
                Button("Done") { focus = nil }
            }
        }
        #endif
    }

    private func row<Trailing: View>(_ symbol: String, _ title: String, @ViewBuilder trailing: () -> Trailing) -> some View {
        HStack(spacing: 12) {
            Image(systemName: symbol)
                .foregroundStyle(.orange)
                .frame(width: 32)
            Text(title)
            Spacer(minLength: 8)
            trailing()
        }
        .frame(minHeight: 48)
    }

    private func number(_ value: Binding<Double>, unit: String, field: Field) -> some View {
        HStack(spacing: 4) {
            TextField(unit, value: value, format: .number.precision(.fractionLength(0...1)))
                .multilineTextAlignment(.trailing)
                .font(.body.weight(.semibold))
                .monospacedDigit()
                .frame(width: 70)
                .focused($focus, equals: field)
                #if os(iOS)
                .keyboardType(.decimalPad)
                #endif
            Text(unit).foregroundStyle(.secondary).frame(width: 24, alignment: .leading)
        }
    }
}
