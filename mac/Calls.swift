import AppKit
import AVFoundation
import CoreAudio
import Observation

struct Caller: Equatable { let family, name: String }

/// An app in a call the AI hasn't joined.
struct Waiting: Identifiable, Equatable {
    let caller: Caller, cable: Sound.Cable?, problem: String?     // the virtual microphone it listens to, or why it can't hear us
    var id: String { caller.family }
}

/// A call the AI is in, or was.
@MainActor @Observable final class OnCall: Identifiable {
    let id = UUID().uuidString, caller: Caller, cable: Sound.Cable?, started = Date(), chat = Chat()
    fileprivate(set) var ended: Date?
    fileprivate(set) var silent = false            // we hear nothing at all: most likely missing permission
    @ObservationIgnored fileprivate var tap: Tap?
    @ObservationIgnored fileprivate var joined: Date?          // when the engine was asked to answer
    @ObservationIgnored fileprivate var gone = 0   // seconds since the app let go of the microphone
    @ObservationIgnored fileprivate var heard = Date()
    init(_ c: Caller, _ cable: Sound.Cable?) { caller = c; self.cable = cable }
}

/// Notices when any app is in a call, connects the AI to it, and puts everything back afterwards.
/// "In a call" means one app is using the microphone and playing sound at the same time.
/// Every call the AI takes gets a virtual microphone to itself, so callers never hear each other's answers. The AI takes two at once.
@MainActor @Observable final class Calls {
    private(set) var waiting: [Waiting] = []
    private(set) var all: [OnCall] = []            // newest first; one that has just ended stays while you're reading it
    var showing = false                            // the Calls screen, rather than your own
    var picked: String?
    var saved = 0                                  // goes up when there's a new transcript on disk
    var live: [OnCall] { all.filter { $0.ended == nil } }
    var shown: OnCall? { all.first { $0.id == picked } ?? live.first }

    @ObservationIgnored private var asked = false              // for the microphone, this time round
    @ObservationIgnored private var armed = false              // standing in as the Mac's microphone
    @ObservationIgnored private var pass: [String: Passthrough] = [:]      // cable -> your voice
    @ObservationIgnored private var heard: Set<AudioObjectID> = []          // microphones we notice being opened
    @ObservationIgnored private weak var engine: Engine?
    @ObservationIgnored private var timer: Timer?
    @ObservationIgnored private var streak: [String: Int] = [:]            // app -> seconds its call has been seen for
    @ObservationIgnored private var declined: Set<String> = []             // you took these over: stay out until they end
    @ObservationIgnored private let ringer = Ringer()
    /// An app whose call we answered ourselves. Until the AI is on, the caller hears nothing: you may not know the line is open.
    @ObservationIgnored private var answered: (family: String, at: Date, talking: Bool)?
    @ObservationIgnored private var settled = 0    // how long WhatsApp has used the same microphone
    @ObservationIgnored private var wasOurs = false
    /// Apps that switch microphone mid-call when the Mac's default changes. Browsers don't.
    @ObservationIgnored private var followers = Set((UserDefaults.standard.stringArray(forKey: "followers") ?? []) + [Ringer.app])

    /// Things that use the microphone and sound without being calls.
    private static let ignore = ["com.apple.CoreSpeech", "com.apple.Siri", "com.apple.assistantd", "com.apple.QuickTimePlayerX", "com.apple.VoiceMemos",
                                 "com.apple.garageband", "com.apple.logic", "com.apple.controlcenter", "com.obsproject.obs-studio", "org.audacityteam.audacity"]
    private static let names = ["com.apple.avconferenced": "FaceTime", "com.apple.WebKit.GPU": "Safari"]

    func watch(_ e: Engine) {
        engine = e
        Self.restoreMic()                          // in case we were cut off last time
        timer = Timer.scheduledTimer(withTimeInterval: 1, repeats: true) { _ in MainActor.assumeIsolated { self.look() } }
        timer?.tolerance = 0.2
        // The moment any app opens a virtual microphone, start passing your voice through.
        listen()
    }
    private func listen() {
        for d in Sound.cables.compactMap({ Sound.device($0.uid) }) where heard.insert(d).inserted {
            var a = Sound.address(kAudioDevicePropertyDeviceIsRunningSomewhere)
            AudioObjectAddPropertyListenerBlock(d, &a, .main) { _, _ in MainActor.assumeIsolated { if self.armed { self.route() } } }
        }
    }

    /// Opening a microphone while macOS is still asking about it would freeze the window until you answered. Ask first.
    private func allowed() -> Bool {
        let s = AVCaptureDevice.authorizationStatus(for: .audio)
        if s != .authorized && !asked {
            asked = true
            AVCaptureDevice.requestAccess(for: .audio) { ok in Task { @MainActor in if !ok { self.engine?.micDenied = true } } }
        }
        return s == .authorized
    }

    private func others() -> [Sound.User] {
        let mine = [getpid(), engine?.pid ?? 0]
        return Sound.users().filter { !mine.contains($0.pid) }
    }

    private func look() {
        guard let engine else { return }
        engine.send("alive")                       // if these stop, the engine gives the Mac its microphone back
        let on = engine.state.settings.calls != "off" && engine.state.cable && engine.state.loaded
        if on && allowed() { arm() } else if armed { disarm() }

        let users = others()
        let apps = Dictionary(grouping: users.filter { u in !u.family.isEmpty && u.family != Bundle.main.bundleIdentifier && !Self.ignore.contains { u.family.hasPrefix($0) } }, by: \.family)
        func mics(_ f: String) -> [String] { (apps[f] ?? []).filter(\.listening).flatMap { Sound.microphones($0.id) } }
        for c in live {
            if !engine.state.calls.contains(c.id) && !engine.state.busy, let j = c.joined, Date().timeIntervalSince(j) > 3 { leave(c); continue }    // ended from our side
            guard let cable = c.cable else { continue }                                      // through the room: nothing to watch
            let users = apps[c.caller.family] ?? [], reading = mics(c.caller.family)
            c.gone = users.contains(where: \.listening) ? 0 : c.gone + 1
            if c.gone >= 3 { leave(c); continue }                                             // they hung up
            if c.joined != nil, Date().timeIntervalSince(c.heard) > 12, users.contains(where: \.playing) { c.silent = true }
            if !reading.contains(cable.uid), reading.contains(where: Sound.isCable), followers.insert(c.caller.family).inserted {
                UserDefaults.standard.set(Array(followers), forKey: "followers")              // steer() brings it straight back
            }
        }
        declined = declined.filter { f in apps[f]?.contains(where: \.listening) == true }

        // WhatsApp opens the Mac's default microphone for a moment before its own choice: wait until it has settled.
        let whats = mics(Ringer.app), ours = whats.contains(where: Sound.isCable)
        settled = whats.isEmpty ? 0 : ours == wasOurs ? settled + 1 : 0
        wasOurs = ours
        if settled >= 3 { Ringer.deaf = !ours }
        if let a = answered {
            let open = apps[a.family]?.contains(where: \.listening) == true
            if open { answered?.talking = true } else if a.talking || Date().timeIntervalSince(a.at) > 20 { answered = nil }      // over, or it never started
        }
        if armed, Ringer.ready, engine.state.settings.calls == "auto" {
            let free = answered == nil && !engine.state.busy && live.count < 2 && !live.contains { $0.caller.family == Ringer.app }
            ringer.look(press: free) { self.answered = $0 ? (Ringer.app, .now, false) : nil; self.declined.remove(Ringer.app); self.route() }
        }

        let taken = Set(live.map(\.caller.family))
        let found = !armed ? [] : apps.filter { f, u in !taken.contains(f) && u.contains(where: \.listening) && u.contains(where: \.playing) }.keys.sorted()
        streak = Dictionary(uniqueKeysWithValues: found.map { ($0, (streak[$0] ?? -1) + 1) })
        let cables = Sound.cables
        let now = found.map { f in
            let name = Self.name(f), reading = mics(f), cable = cables.first { reading.contains($0.uid) }
            let clash = live.first { $0.cable == cable && cable != nil }
            let free = cables.first { c in !live.contains { $0.cable == c } }
            let problem: String? = if live.count >= 2 { "The AI is already on two calls. End or take over one first."
            } else if let clash {
                "This call shares a microphone with \(clash.caller.name). Choose Default as the microphone in \(name), or \(free?.name ?? "another one")."
            } else if cable == nil && !reading.isEmpty && f == Ringer.app {
                "WhatsApp is using your real microphone. Open the audio menu in its call window and choose “Use system setting” as the microphone."
            } else if cable == nil && !reading.isEmpty {
                "\(name) is using your real microphone, so callers can't hear the AI. Choose Default as the microphone in \(name), then call again."
            } else { nil }
            return Waiting(caller: Caller(family: f, name: name), cable: cable ?? free, problem: problem)
        }
        if now != waiting { waiting = now }
        // A couple of seconds' patience: ringing tones and "check your camera" pages come and go.
        if engine.state.settings.calls == "auto", !engine.state.busy,
           let w = waiting.first(where: { streak[$0.id] ?? 0 >= ($0.id == answered?.family ? 0 : 2) && $0.problem == nil && !declined.contains($0.id) }) { join(w) }
        steer()
        route(users)
    }

    func join(_ w: Waiting) {
        guard let engine, armed, live.count < 2, let cable = w.cable, w.problem == nil, !live.contains(where: { $0.cable == cable || $0.caller == w.caller }) else { return }
        let c = OnCall(w.caller, cable), id = c.id
        let family = w.caller.family, aloud = engine.state.settings.callAloud
        add(c)
        if answered?.family == w.id { answered = nil }
        waiting.removeAll { $0.id == w.id }
        route()                                    // from here the caller hears the AI, not you
        Task {
            do {                                   // off the main thread: macOS may stop here to ask for permission
                let tap = try await Task.detached { try Tap(family: family, aloud: aloud) { [weak c, weak engine = engine] pcm in
                    let sound = pcm.contains { $0 != 0 }, text = pcm.base64EncodedString()
                    DispatchQueue.main.async { MainActor.assumeIsolated {
                        if sound { c?.heard = .now; if c?.silent == true { c?.silent = false } }
                        engine?.sendSound(id, text)
                    } }
                } }.value
                guard c.ended == nil else { tap.stop(); return }
                c.tap = tap; c.joined = .now; c.heard = .now
                engine.send("call", ["via": "app", "app": w.caller.name, "line": id, "cable": cable.name])
            } catch { engine.state.error = error.localizedDescription; leave(c); done() }
        }
    }

    /// A call held through the room's speakers and microphone, for apps that can't be connected.
    func joinRoom() {
        guard let engine, !live.contains(where: { $0.cable == nil }) else { return }
        let c = OnCall(Caller(family: "", name: "Speakers"), nil)
        c.joined = Date().addingTimeInterval(20)   // macOS may ask for the microphone first
        add(c)
        engine.start(room: c.id)
    }

    private func add(_ c: OnCall) {
        all.insert(c, at: 0); picked = c.id
        engine?.chats[c.id] = c.chat
        all.removeAll { $0.ended != nil }
    }

    /// Stop talking and hand the call back: the caller hears you again.
    func leave(_ c: OnCall) {
        guard c.ended == nil else { return }
        c.tap?.stop(); c.tap = nil
        c.ended = .now; c.silent = false; c.chat.quiet()
        engine?.chats[c.id] = nil
        if c.cable != nil { declined.insert(c.caller.family) }
        engine?.send("stop", ["line": c.id])
        if picked != c.id { all.removeAll { $0.id == c.id } }
        saved += 1
        route()
    }
    /// Finished reading a call that has ended.
    func done() { all.removeAll { $0.ended != nil }; picked = live.first?.id }
    func close() { live.forEach(leave); disarm() }

    // ---- standing in for the Mac's microphone
    /// The real microphone while we stand in for it.
    static var realMic: String? { UserDefaults.standard.string(forKey: "microphone") }

    private func arm() {
        Sound.showMics(3); listen()
        guard var now = Sound.inputUID else { return }
        if Sound.isCable(now) {
            if Self.realMic != nil { armed = true; return }
            guard let real = Sound.anyRealMic else { return }     // left over from last time: never take our own for the real one
            now = real
        }
        UserDefaults.standard.set(now, forKey: "microphone")      // first time, or you just plugged in a headset
        UserDefaults.standard.synchronize()
        guard let first = Sound.cables.first else { return }
        armed = Sound.setInput(first.uid)
        steer(); route()
    }
    private func disarm() { armed = false; route(); Self.restoreMic(); Sound.showMics(1) }

    /// Keep a free cable as the Mac's microphone, so the next app to start a call gets one to itself.
    private func steer() {
        guard armed else { return }
        let stay = live.first { followers.contains($0.caller.family) }?.cable
        let free = Sound.cables.first { c in !live.contains { $0.cable == c } }
        if let want = stay ?? free, Sound.inputUID != want.uid { Sound.setInput(want.uid) }
    }

    /// Your voice goes into every cable an app is listening to, except where the AI is talking.
    private func route(_ users: [Sound.User]? = nil) {
        let reading = !armed ? [] : Set((users ?? others()).filter { $0.listening && $0.family != answered?.family }.flatMap { Sound.microphones($0.id) })
        var mic = Self.realMic ?? "BuiltInMicrophoneDevice"
        if Sound.device(mic) == nil { mic = Sound.anyRealMic ?? mic }      // the headset was unplugged
        for c in Sound.cables {
            let want = reading.contains(c.uid) && !live.contains { $0.cable == c }
            if let p = pass[c.uid], !want || p.mic != mic { p.stop(); pass[c.uid] = nil }
            if want && pass[c.uid] == nil { pass[c.uid] = Passthrough(mic: mic, cable: c) }
        }
    }
    static func restoreMic() {
        guard let was = realMic else { return }
        if Sound.isCable(Sound.inputUID), !Sound.setInput(was), !(Sound.anyRealMic.map { Sound.setInput($0) } ?? false) { return }     // still ours: remember for next time
        UserDefaults.standard.removeObject(forKey: "microphone")
        UserDefaults.standard.synchronize()
    }

    private static func name(_ family: String) -> String {
        if let n = names[family] { return n }
        guard let u = NSWorkspace.shared.urlForApplication(withBundleIdentifier: family) else { return family.components(separatedBy: ".").last?.capitalized ?? family }
        return FileManager.default.displayName(atPath: u.path).replacingOccurrences(of: ".app", with: "")
    }
}
