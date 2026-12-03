import SwiftData
import SwiftUI

@main
struct DhoopApp: App {
    @State private var history: History

    init() {
        Key.registerDefaults()
        let container: ModelContainer
        do {
            container = try ModelContainer(for: MinuteRecord.self)
        } catch {
            // Store couldn't open (e.g. a schema change during development): keep running in memory.
            container = try! ModelContainer(for: MinuteRecord.self,
                                            configurations: ModelConfiguration(isStoredInMemoryOnly: true))
        }
        _history = State(initialValue: History(container: container))
    }

    var body: some Scene {
        WindowGroup {
            ContentView(history: history)
                .tint(.orange)
        }
        #if os(macOS)
        .defaultSize(width: 460, height: 900)
        #endif
    }
}
