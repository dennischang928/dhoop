import CoreBluetooth
import Foundation
import Observation
import os

/// One reading from the board (25 per second).
struct Sample: Identifiable {
    let id: Int
    var yaw = 0.0, pitch = 0.0, roll = 0.0
    var bpm = 0.0, pulse = 0.0, irK = 0.0
    var quality = 0        // signal quality 0-100
    var moving = false     // board is moving, heart-rate updates paused
    var steps = 0          // steps this session (keeps counting if the board restarts)
    var activity = 0       // 0 still, 1 moving, 2 walking, 3 running
    var cadence = 0        // steps per minute, 0 when not walking/running
    var boardSteps = 0     // the board's own count since it powered on
    var demo = false       // made by Demo mode, not a real band

    var time: Double { Double(id) / 25.0 }
    var onSkin: Bool { irK > 20 }
}

struct FoundDevice: Identifiable {
    let id: UUID
    let name: String
    var rssi: Int
    let peripheral: CBPeripheral
}

enum LinkState: Equatable {
    case idle, scanning, connecting, connected
    case reconnecting   // connection dropped; waiting for the board to come back
    case poweredOff, unauthorized, unsupported
}

/// Finds the Dhoop board over BLE, subscribes to its UART stream and keeps recent history.
///
/// The board sends lines like
/// `yaw:12.3,pitch:-4.5,roll:1.2,bpm:72,pulse:31.4,ir_k:118.2,q:64,mot:0,steps:1234,act:2,spm:108`
/// on the Nordic UART Service TX characteristic. Writing "z" to RX zeros yaw.
///
/// Stability: the last board is remembered and reconnected on launch, and if the
/// link drops (out of range, board reset) the app asks iOS to reconnect. iOS keeps
/// that request open until the board is back, so it reconnects on its own.
///
/// Demo mode feeds fake lines from `DemoFeed` into the same parser instead.
@Observable
final class SensorLink: NSObject {
    static let nusService = CBUUID(string: "6E400001-B5A3-F393-E0A9-E50E24DCCA9E")
    static let nusRX = CBUUID(string: "6E400002-B5A3-F393-E0A9-E50E24DCCA9E")
    static let nusTX = CBUUID(string: "6E400003-B5A3-F393-E0A9-E50E24DCCA9E")
    static let historyLength = 250   // 10 s
    static let lastDeviceKey = "lastDeviceID"   // UserDefaults key for the remembered board

    private(set) var devices: [FoundDevice] = []
    private(set) var deviceName = ""
    private(set) var isDemo = false
    private var bleState: LinkState = .idle
    var state: LinkState { isDemo ? .connected : bleState }
    /// Every parsed sample goes here too (History uses it).
    @ObservationIgnored var onSample: ((Sample) -> Void)?
    private(set) var latest = Sample(id: 0)
    private(set) var history: [Sample] = []
    private(set) var sessionSteps = 0
    let recorder = Recorder()

    @ObservationIgnored private var central: CBCentralManager!
    @ObservationIgnored private var peripheral: CBPeripheral?
    @ObservationIgnored private var rx: CBCharacteristic?
    @ObservationIgnored private var buffer = Data()
    @ObservationIgnored private var count = 0
    @ObservationIgnored private var autoReconnect = false   // false after the user taps Disconnect
    @ObservationIgnored private var lastBoardSteps = 0       // the board's own count in the last line
    @ObservationIgnored private var demoFeed: DemoFeed?
    @ObservationIgnored private var demoTimer: Timer?
    @ObservationIgnored private let log = Logger(subsystem: "edu.neu.ge1111.dhoop", category: "ble")

    override init() {
        super.init()
        central = CBCentralManager(delegate: self, queue: nil)
    }

    // MARK: Actions

    func startScan() {
        guard central.state == .poweredOn, !isDemo else { return }
        devices = []
        bleState = .scanning
        central.scanForPeripherals(withServices: nil)
    }

    func connect(_ device: FoundDevice) {
        connect(device.peripheral, name: device.name)
    }

    private func connect(_ p: CBPeripheral, name: String) {
        central.stopScan()
        bleState = .connecting
        deviceName = name
        peripheral = p
        p.delegate = self
        central.connect(p)   // stays pending until the board is in range
    }

    /// Reconnects to the board used last time, if there is one. Returns false if not.
    private func connectToRememberedBoard() -> Bool {
        guard let saved = UserDefaults.standard.string(forKey: Self.lastDeviceKey),
              let id = UUID(uuidString: saved),
              let p = central.retrievePeripherals(withIdentifiers: [id]).first else { return false }
        log.info("reconnecting to remembered board")
        connect(p, name: p.name ?? "Dhoop")
        return true
    }

    /// User tapped Disconnect (or Cancel): drop the link and stop auto-reconnect.
    func disconnect() {
        autoReconnect = false
        if let p = peripheral {
            central.cancelPeripheralConnection(p)
        }
        endConnection()
        startScan()
    }

    /// Forgets the current board and closes any open recording.
    private func endConnection() {
        peripheral = nil
        rx = nil
        recorder.stop()   // close the CSV file cleanly
        bleState = .idle
    }

    /// Starts the session step count again from 0.
    func resetSteps() {
        sessionSteps = 0
    }

    func zeroYaw() {
        if let demoFeed {
            demoFeed.zeroYaw()
            return
        }
        guard let p = peripheral, let rx else { return }
        let type: CBCharacteristicWriteType = rx.properties.contains(.writeWithoutResponse) ? .withoutResponse : .withResponse
        p.writeValue(Data("z".utf8), for: rx, type: type)
    }

    // MARK: Demo

    /// Swaps the real band for the fake one. The remembered board is kept.
    func startDemo() {
        guard !isDemo else { return }
        autoReconnect = false
        if let p = peripheral { central.cancelPeripheralConnection(p) }
        central.stopScan()
        endConnection()
        resetData()
        let feed = DemoFeed()
        demoFeed = feed
        isDemo = true
        deviceName = "Demo"
        let timer = Timer(timeInterval: 1.0 / 25, repeats: true) { [weak self] _ in
            self?.ingest(feed.nextLine())
        }
        RunLoop.main.add(timer, forMode: .common)   // keeps running while scrolling
        demoTimer = timer
    }

    func stopDemo() {
        guard isDemo else { return }
        demoTimer?.invalidate()
        demoTimer = nil
        demoFeed = nil
        recorder.stop()
        isDemo = false
        resetData()
        deviceName = ""
        switch central.state {
        case .poweredOn: if !connectToRememberedBoard() { startScan() }
        case .poweredOff: bleState = .poweredOff
        case .unauthorized: bleState = .unauthorized
        case .unsupported: bleState = .unsupported
        default: break
        }
    }

    // MARK: Parsing

    private func resetData() {
        history = []
        latest = Sample(id: 0)
        count = 0
        buffer = Data()
    }

    private func ingest(_ line: String) {
        var v: [String: Double] = [:]
        for part in line.split(separator: ",") {
            let kv = part.split(separator: ":", maxSplits: 1)
            guard kv.count == 2,
                  let value = Double(kv[1].trimmingCharacters(in: .whitespacesAndNewlines)) else { continue }
            v[kv[0].trimmingCharacters(in: .whitespaces)] = value
        }
        guard !v.isEmpty else { return }   // not a data line (e.g. a boot message)
        countSteps(board: Int(v["steps"] ?? 0))
        // Missing keys count as 0, unknown keys are ignored.
        let s = Sample(id: count,
                       yaw: v["yaw"] ?? 0, pitch: v["pitch"] ?? 0, roll: v["roll"] ?? 0,
                       bpm: v["bpm"] ?? 0, pulse: v["pulse"] ?? 0, irK: v["ir_k"] ?? 0,
                       quality: Int(v["q"] ?? 0), moving: (v["mot"] ?? 0) != 0,
                       steps: sessionSteps, activity: Int(v["act"] ?? 0), cadence: Int(v["spm"] ?? 0),
                       boardSteps: Int(v["steps"] ?? 0), demo: isDemo)
        append(s)
        onSample?(s)
        if count % 125 == 1 && !isDemo {
            log.info("rx \(line, privacy: .public)")
        }
    }

    /// The board counts steps since it powered on. Add only the new steps, so the
    /// session total doesn't jump back to 0 when the board restarts.
    private func countSteps(board: Int) {
        if board >= lastBoardSteps {
            sessionSteps += board - lastBoardSteps
        } else {
            sessionSteps += board   // board restarted and counts from 0 again
        }
        lastBoardSteps = board
    }

    private func append(_ s: Sample) {
        count += 1
        latest = s
        history.append(s)
        if history.count > Self.historyLength {
            history.removeFirst(history.count - Self.historyLength)
        }
        recorder.write(s)
    }
}

// MARK: - CBCentralManagerDelegate

extension SensorLink: CBCentralManagerDelegate {
    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        log.info("bluetooth state \(central.state.rawValue)")
        if central.state != .poweredOn && !isDemo {
            endConnection()   // turning Bluetooth off drops every connection
        }
        switch central.state {
        case .poweredOn:
            if !isDemo && !connectToRememberedBoard() { startScan() }
        case .poweredOff: bleState = .poweredOff
        case .unauthorized: bleState = .unauthorized
        case .unsupported: bleState = .unsupported
        default: break
        }
    }

    func centralManager(_ central: CBCentralManager, didDiscover peripheral: CBPeripheral,
                        advertisementData: [String: Any], rssi RSSI: NSNumber) {
        let name = advertisementData[CBAdvertisementDataLocalNameKey] as? String ?? peripheral.name ?? ""
        let uuids = advertisementData[CBAdvertisementDataServiceUUIDsKey] as? [CBUUID] ?? []
        guard name.hasPrefix("Dhoop") || uuids.contains(Self.nusService) else { return }

        if let i = devices.firstIndex(where: { $0.id == peripheral.identifier }) {
            devices[i].rssi = RSSI.intValue
        } else {
            log.info("found \(name, privacy: .public)")
            devices.append(FoundDevice(id: peripheral.identifier, name: name.isEmpty ? "Dhoop" : name,
                                       rssi: RSSI.intValue, peripheral: peripheral))
        }
    }

    func centralManager(_ central: CBCentralManager, didConnect peripheral: CBPeripheral) {
        log.info("connected")
        UserDefaults.standard.set(peripheral.identifier.uuidString, forKey: Self.lastDeviceKey)
        autoReconnect = true
        resetData()
        peripheral.discoverServices([Self.nusService])
    }

    func centralManager(_ central: CBCentralManager, didFailToConnect peripheral: CBPeripheral, error: Error?) {
        log.error("connect failed: \(error?.localizedDescription ?? "?", privacy: .public)")
        guard peripheral == self.peripheral else { return }
        endConnection()
        startScan()
    }

    func centralManager(_ central: CBCentralManager, didDisconnectPeripheral peripheral: CBPeripheral, error: Error?) {
        log.info("disconnected: \(error?.localizedDescription ?? "by request", privacy: .public)")
        // Ignore boards we already let go of (e.g. after the user tapped Disconnect).
        guard peripheral == self.peripheral else { return }
        rx = nil
        if autoReconnect {
            // Unexpected drop: keep the recording file open and ask iOS to reconnect.
            recorder.flush()
            bleState = .reconnecting
            central.connect(peripheral)
        } else {
            endConnection()
            startScan()
        }
    }
}

// MARK: - CBPeripheralDelegate

extension SensorLink: CBPeripheralDelegate {
    func peripheral(_ peripheral: CBPeripheral, didDiscoverServices error: Error?) {
        for service in peripheral.services ?? [] where service.uuid == Self.nusService {
            peripheral.discoverCharacteristics([Self.nusTX, Self.nusRX], for: service)
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverCharacteristicsFor service: CBService, error: Error?) {
        for c in service.characteristics ?? [] {
            if c.uuid == Self.nusTX { peripheral.setNotifyValue(true, for: c) }
            if c.uuid == Self.nusRX { rx = c }
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didUpdateNotificationStateFor characteristic: CBCharacteristic, error: Error?) {
        if characteristic.isNotifying {
            log.info("subscribed to UART stream")
            bleState = .connected
        }
    }

    func peripheral(_ peripheral: CBPeripheral, didUpdateValueFor characteristic: CBCharacteristic, error: Error?) {
        guard let data = characteristic.value else { return }
        buffer.append(data)
        // Lines can arrive split across packets: cut on newlines.
        while let nl = buffer.firstIndex(of: 0x0A) {
            let lineData = buffer[buffer.startIndex..<nl]
            buffer.removeSubrange(buffer.startIndex...nl)
            if let line = String(data: lineData, encoding: .utf8) {
                ingest(line)
            }
        }
        if buffer.count > 1024 { buffer.removeAll() }
    }
}
