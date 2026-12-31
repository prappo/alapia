import AppKit
import AVFoundation
import CoreAudio
import Observation

// What the engine process tells us. Names match engine/main.py.
struct Lang: Decodable, Identifiable, Hashable { let id, name, native: String; let bytes: Int; let basic: Bool; let greeting: String }
struct Choice: Decodable, Identifiable, Hashable { let id, name, detail: String; let bytes: Int; let installed: Bool; var expressive: Bool? }
struct Job: Decodable { let title: String; let done, total: Int; var part: Double { min(1, Double(done) / Double(max(total, 1))) } }
struct Stored: Decodable, Identifiable { let kind, id, title: String; let bytes: Int }
struct Prefs: Decodable {
    var language = "en", model = "", asr = "", voice = "", echo = "cancel", calls = "off", callNotes = "", callGreeting = ""
    var speed = 1.0, pause = 0.5, callAloud = false, ready = false
}
struct Snapshot: Decodable {
    var loaded = false, busy = true, status = "Starting…", error = "", listening = false, calls: [String] = [], cable = false
    var recommended = "", jobs: [String: Job] = [:], haveLanguages: [String] = [], settings = Prefs()
    var models: [Choice] = [], asrChoices: [Choice] = [], voices: [Choice] = [], storage: [Stored] = []
    var myVoice = false, script: [String] = [], addonBytes = 0
}
struct Usage: Decodable { let cpu, mb, modelMb: Int }
private struct Message: Decodable {
    let kind: String
    var text, note, mode, home, line: String?
    var languages: [Lang]?, jobs: [String: Job]?, knowledge: [Fact]?
    var me, ai, seconds: Double?
    var turn, left: Int?
}
/// Copying your voice: wait | record | copy | done
struct Recording { let mode: String, left: Int, level: Double }

struct Line: Identifiable, Equatable { let id = UUID(); let mine: Bool; var text: String; var note = ""; var turn = -1 }

/// Sound levels change 20 times a second. They live outside the observed state so only the ribbon redraws.
final class Meter { var me = 0.0, ai = 0.0 }

/// One conversation as shown on screen: yours, or one call's.
@MainActor @Observable final class Chat {
    var lines: [Line] = []
    var partial = ""
    var mode = "listening"                        // listening | thinking | speaking
    var delay: Double?                            // seconds the last answer took
    @ObservationIgnored let meter = Meter()

    fileprivate func take(_ m: Message) {
        switch m.kind {
        case "level":
            meter.me = m.me ?? 0; meter.ai = m.ai ?? 0
            if let new = m.mode, new != mode { mode = new }
        case "partial": partial = m.text ?? ""
        case "user":
            partial = ""
            if let t = m.text, !t.isEmpty { add(Line(mine: true, text: t, note: m.note ?? "")) }
        case "bot":
            if let last = lines.indices.last, !lines[last].mine, lines[last].turn == m.turn { lines[last].text += " " + (m.text ?? "") }
            else { add(Line(mine: false, text: m.text ?? "", turn: m.turn ?? -1)) }
        case "latency": delay = m.seconds
        default: break
        }
    }
    func quiet() { meter.me = 0; meter.ai = 0; partial = "" }
    private func add(_ l: Line) { lines.append(l); if lines.count > 100 { lines.removeFirst(30) } }
}

@MainActor @Observable final class Engine {
    var state = Snapshot()
    var languages: [Lang] = []
    var knowledge: [Fact] = []
    let me = Chat()                               // your own conversation with the assistant
    @ObservationIgnored var chats: [String: Chat] = [:]        // one for each call
    var usage: Usage?
    var crashed = false
    var micDenied = false
    var recording: Recording?
    var home = ""                                 // folder with models, settings and transcripts
    @ObservationIgnored private var process: Process?
    @ObservationIgnored private var input: FileHandle?

    var language: Lang? { languages.first { $0.id == state.settings.language } }
    var model: Choice? { state.models.first { $0.id == state.settings.model } }

    var pid: pid_t { process?.processIdentifier ?? 0 }

    func launch() {
        let res = Bundle.main.resourceURL!, env = ProcessInfo.processInfo.environment
        let support = env["ALAPIA_HOME"].map { URL(fileURLWithPath: $0) }
            ?? FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0].appending(path: "Alapia")
        // The app was called Duplex at first: bring its models, settings and calls along.
        let old = support.deletingLastPathComponent().appending(path: "Duplex")
        if env["ALAPIA_HOME"] == nil, !FileManager.default.fileExists(atPath: support.path), NSRunningApplication.runningApplications(withBundleIdentifier: "local.duplex.voice").isEmpty {
            try? FileManager.default.moveItem(at: old, to: support)
        }
        try? FileManager.default.createDirectory(at: support, withIntermediateDirectories: true)
        let log = support.appending(path: "engine.log")
        FileManager.default.createFile(atPath: log.path, contents: nil)
        signal(SIGPIPE, SIG_IGN)
        let p = Process(), out = Pipe(), inp = Pipe()
        p.executableURL = res.appending(path: "python/bin/python3")
        p.arguments = ["-W", "ignore", res.appending(path: "engine/main.py").path]
        p.environment = env.merging(["ALAPIA_HOME": support.path, "PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1", "PYTHONUTF8": "1"]) { $1 }
        p.standardInput = inp; p.standardOutput = out
        p.standardError = (try? FileHandle(forWritingTo: log)) ?? .nullDevice
        p.terminationHandler = { q in Task { @MainActor in if self.process === q { self.crashed = true; self.state.listening = false } } }
        do { try p.run() } catch { crashed = true; return }
        process = p; input = inp.fileHandleForWriting; crashed = false; state = Snapshot()
        let reader = out.fileHandleForReading
        Thread.detachNewThread {
            let decoder = JSONDecoder(); decoder.keyDecodingStrategy = .convertFromSnakeCase
            var buffer = Data()
            while case let chunk = reader.availableData, !chunk.isEmpty {
                buffer.append(chunk)
                while let end = buffer.firstIndex(of: 10) {
                    let line = Data(buffer[buffer.startIndex..<end])
                    buffer = Data(buffer[(end + 1)...])
                    guard let m = try? decoder.decode(Message.self, from: line) else { continue }
                    let snap = m.kind == "state" ? try? decoder.decode(Snapshot.self, from: line) : nil
                    let use = m.kind == "usage" ? try? decoder.decode(Usage.self, from: line) : nil
                    DispatchQueue.main.async { MainActor.assumeIsolated { self.take(m, snap, use) } }
                }
            }
        }
        send("hello")
    }

    func quit() {
        guard let p = process else { return }
        process = nil
        try? input?.close()                       // the engine tidies up and leaves when this closes
        let limit = Date().addingTimeInterval(4)
        while p.isRunning && Date() < limit { usleep(20_000) }
        if p.isRunning { p.terminate() }
    }

    func send(_ what: String, _ more: [String: Any] = [:]) {
        guard var d = try? JSONSerialization.data(withJSONObject: more.merging(["do": what]) { $1 }) else { return }
        d.append(10)
        try? input?.write(contentsOf: d)
    }
    func sendSound(_ line: String, _ base64: String) { try? input?.write(contentsOf: Data("{\"do\":\"sound\",\"line\":\"\(line)\",\"pcm\":\"\(base64)\"}\n".utf8)) }
    func set(_ key: String, _ value: Any) { send("set", [key: value]) }
    func teach(_ f: Fact) { send("know", ["id": f.id, "title": f.title, "text": f.text, "callers": f.callers]) }
    func change(_ key: String, _ value: String) { send("change", ["key": key, "value": value]) }

    /// macOS asks for the microphone on behalf of this app, so ask before the engine needs it.
    func start(room line: String? = nil) {
        AVCaptureDevice.requestAccess(for: .audio) { ok in
            Task { @MainActor in
                self.micDenied = !ok
                if ok {
                    let mic = self.micName
                    if let line { self.send("call", ["via": "air", "mic": mic, "line": line]) } else { self.send("start", ["mic": mic]) }
                }
            }
        }
    }
    /// While Alapia stands in as the Mac's microphone, the engine must open the real one.
    private var micName: String { (Calls.realMic ?? (Sound.isCable(Sound.inputUID) ? Sound.anyRealMic : nil)).flatMap(Sound.device).flatMap { Sound.text($0, kAudioObjectPropertyName) } ?? "" }
    func record() {
        AVCaptureDevice.requestAccess(for: .audio) { ok in
            Task { @MainActor in self.micDenied = !ok; if ok { self.send("record", ["mic": self.micName]) } }
        }
    }
    func toggle() { state.listening ? send("stop") : start() }
    func clear() { me.lines = []; me.partial = ""; me.delay = nil; send("forget") }

    private func take(_ m: Message, _ snap: Snapshot?, _ use: Usage?) {
        switch m.kind {
        case "catalogue": languages = m.languages ?? []; home = m.home ?? ""
        case "knowledge": knowledge = m.knowledge ?? []
        case "state":
            guard let snap else { return }
            if snap.settings.language != state.settings.language || !snap.listening { me.quiet() }
            state = snap
        case "recording": recording = m.mode?.isEmpty == false ? Recording(mode: m.mode!, left: m.left ?? 0, level: m.me ?? 0) : nil
        case "progress": state.jobs = m.jobs ?? [:]
        case "usage": usage = use
        case "error": state.error = m.text ?? ""
        default: (m.line == nil ? me : chats[m.line!])?.take(m)
        }
    }
}

func size(_ bytes: Int) -> String { bytes == 0 ? "" : ByteCountFormatter.string(fromByteCount: Int64(bytes), countStyle: .file) }
