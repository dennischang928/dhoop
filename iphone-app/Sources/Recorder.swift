import Foundation
import Observation

/// A saved CSV recording in the app's Documents folder.
struct Recording: Identifiable {
    let url: URL
    let date: Date               // when the recording started (file creation time)
    let duration: TimeInterval   // last write minus first write
    let size: Int                // bytes

    var id: URL { url }
}

/// Writes every sample to a CSV file while recording is on.
///
/// One file per session, e.g. `Documents/Dhoop-2026-12-01_14-30-05.csv`:
///
///     time_s,timestamp,yaw,pitch,roll,bpm,pulse,ir_k,q,mot,steps,act,spm
///     0.012,2026-12-01T19:30:05.123Z,12.3,-4.5,1.2,72.0,31.4,118.2,64,0,1234,2,108
///
/// Rows are collected in memory and appended to the file about once a second,
/// so the file is never rewritten.
@Observable
final class Recorder {
    private(set) var isRecording = false
    private(set) var startDate = Date.now
    private(set) var sampleCount = 0
    private(set) var recordings: [Recording] = []

    @ObservationIgnored private var file: FileHandle?
    @ObservationIgnored private var fileURL: URL?
    @ObservationIgnored private var pending = ""
    @ObservationIgnored private var pendingRows = 0

    private static let header = "time_s,timestamp,yaw,pitch,roll,bpm,pulse,ir_k,q,mot,steps,act,spm\n"
    private static let timestampStyle = Date.ISO8601FormatStyle(includingFractionalSeconds: true)
    private static let fileNameFormatter: DateFormatter = {
        let f = DateFormatter()
        f.locale = Locale(identifier: "en_US_POSIX")
        f.dateFormat = "yyyy-MM-dd_HH-mm-ss"
        return f
    }()

    init() {
        refresh()
    }

    func start() {
        guard !isRecording else { return }
        let now = Date.now
        let url = URL.documentsDirectory
            .appending(path: "Dhoop-\(Self.fileNameFormatter.string(from: now)).csv")
        guard FileManager.default.createFile(atPath: url.path(), contents: Data(Self.header.utf8)),
              let handle = try? FileHandle(forWritingTo: url) else { return }
        _ = try? handle.seekToEnd()
        file = handle
        fileURL = url
        startDate = now
        sampleCount = 0
        isRecording = true
    }

    func write(_ s: Sample) {
        guard isRecording else { return }
        let now = Date.now
        let row = [
            String(format: "%.3f", now.timeIntervalSince(startDate)),
            now.formatted(Self.timestampStyle),
            "\(s.yaw)", "\(s.pitch)", "\(s.roll)",
            "\(s.bpm)", "\(s.pulse)", "\(s.irK)",
            "\(s.quality)", s.moving ? "1" : "0",
            "\(s.steps)", "\(s.activity)", "\(s.cadence)",
        ].joined(separator: ",")
        pending += row + "\n"
        pendingRows += 1
        sampleCount += 1
        if pendingRows >= 25 { flush() }   // about once a second at 25 Hz
    }

    /// Appends buffered rows to the file.
    func flush() {
        guard let file, !pending.isEmpty else { return }
        try? file.write(contentsOf: Data(pending.utf8))
        pending = ""
        pendingRows = 0
    }

    func stop() {
        guard isRecording else { return }
        flush()
        try? file?.close()
        file = nil
        fileURL = nil
        isRecording = false
        refresh()
    }

    // MARK: Saved recordings

    /// Reloads the list of CSV files (newest first), leaving out the one being written.
    func refresh() {
        let keys: Set<URLResourceKey> = [.creationDateKey, .contentModificationDateKey, .fileSizeKey]
        let urls = (try? FileManager.default.contentsOfDirectory(
            at: URL.documentsDirectory, includingPropertiesForKeys: Array(keys))) ?? []
        recordings = urls
            .filter { $0.pathExtension == "csv" && $0 != fileURL }
            .map { url in
                let values = try? url.resourceValues(forKeys: keys)
                let start = values?.creationDate ?? .distantPast
                let end = values?.contentModificationDate ?? start
                return Recording(url: url, date: start, duration: max(0, end.timeIntervalSince(start)),
                                 size: values?.fileSize ?? 0)
            }
            .sorted { $0.date > $1.date }
    }

    func delete(at offsets: IndexSet) {
        for i in offsets {
            try? FileManager.default.removeItem(at: recordings[i].url)
        }
        refresh()
    }

    func delete(_ recording: Recording) {
        try? FileManager.default.removeItem(at: recording.url)
        refresh()
    }
}
