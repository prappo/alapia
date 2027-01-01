import AppKit
import SwiftUI

/// Presses Accept when WhatsApp rings. A ringing call is a window of its own, and its button has the same hidden name in every language.
/// Only the hidden names of controls in windows that have just opened are read: never titles, chats or messages.
final class Ringer: @unchecked Sendable {
    static let app = "net.whatsapp.WhatsApp"
    static let patience = 5.0                      // seconds of ringing, so you can answer first
    static var on: Bool { UserDefaults.standard.bool(forKey: "answerWhatsApp") }
    /// WhatsApp was last seen using your real microphone, chosen in its own menu. Then we don't answer: the caller would hear your room, not the AI.
    static var deaf: Bool {
        get { UserDefaults.standard.bool(forKey: "whatsAppDeaf") }
        set { if newValue != deaf { UserDefaults.standard.set(newValue, forKey: "whatsAppDeaf") } }
    }
    static var ready: Bool { on && allowed && !deaf && !Driver.outdated }
    static var allowed: Bool { AXIsProcessTrusted() }
    /// macOS shows its own window about this, once.
    static func ask() { _ = AXIsProcessTrustedWithOptions(["AXTrustedCheckOptionPrompt": true] as CFDictionary) }

    private let queue = DispatchQueue(label: "ringer")         // another app may be slow to reply: never wait for it on the main thread
    private var windows: [(window: AXUIElement, since: Date, rings: Date?)] = []
    private var looking = false                    // main thread only

    /// Call once a second. `press` is false when nobody could take the call.
    /// Says true just before it answers, so your microphone is off by then, and false if that didn't work.
    @MainActor func look(press: Bool, answering: @escaping @MainActor (Bool) -> Void) {
        guard !looking, let pid = NSRunningApplication.runningApplications(withBundleIdentifier: Self.app).first?.processIdentifier else { return }
        looking = true
        queue.async {
            let accept = self.check(pid)
            DispatchQueue.main.async { MainActor.assumeIsolated {
                guard press, let accept else { self.looking = false; return }
                answering(true)
                self.queue.async {
                    let ok = AXUIElementPerformAction(accept, kAXPressAction as CFString) == .success
                    DispatchQueue.main.async { MainActor.assumeIsolated { self.looking = false; if !ok { answering(false) } } }
                }
            } }
        }
    }

    /// The Accept button of a call that has rung for long enough.
    private func check(_ pid: pid_t) -> AXUIElement? {
        let root = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(root, 1)
        let open = Self.get(root, kAXWindowsAttribute) as? [AXUIElement] ?? []
        windows.removeAll { w in !open.contains { CFEqual($0, w.window) } }
        for w in open where !windows.contains(where: { CFEqual($0.window, w) }) { windows.append((w, .now, nil)) }
        for i in windows.indices where windows[i].rings != nil || Date().timeIntervalSince(windows[i].since) < 6 {
            var left = 400, accept: AXUIElement?, video = false
            Self.find(windows[i].window, 0, &left) { id, e in
                if id == "CallUI_AcceptButton" { accept = e } else if id == "CallUI_AVAcceptButton" { video = true }
            }
            guard let accept, !video else { windows[i].rings = nil; continue }      // a video answer could turn your camera on
            let since = windows[i].rings ?? .now
            windows[i].rings = since
            if Date().timeIntervalSince(since) >= Self.patience { return accept }
        }
        return nil
    }
    private static func get(_ e: AXUIElement, _ k: String) -> AnyObject? { var v: AnyObject?; AXUIElementCopyAttributeValue(e, k as CFString, &v); return v }
    private static func find(_ e: AXUIElement, _ depth: Int, _ left: inout Int, _ each: (String, AXUIElement) -> Void) {
        left -= 1
        let id = get(e, kAXIdentifierAttribute) as? String ?? ""
        if left < 0 || depth > 14 || id.hasPrefix("ChatList") { return }
        if !id.isEmpty { each(id, e) }
        for c in get(e, kAXChildrenAttribute) as? [AXUIElement] ?? [] { find(c, depth + 1, &left, each) }
    }
}

struct AnswerRow: View {
    @Environment(Engine.self) private var engine
    @AppStorage("answerWhatsApp") private var on = false
    @AppStorage("whatsAppDeaf") private var deaf = false
    @State private var allowed = Ringer.allowed
    var body: some View {
        let auto = engine.state.settings.calls == "auto"
        LabeledContent {
            Toggle("Answer WhatsApp calls for me", isOn: $on).labelsHidden().toggleStyle(.switch).tint(.other)
        } label: {
            Text("Answer WhatsApp calls for me")
            Text(!auto ? "Choose “The AI takes over” above to use this."
                 : "After \(Int(Ringer.patience)) seconds of ringing, whoever is calling. Keep WhatsApp open and your Mac unlocked.")
        }
        .disabled(!auto)
        .onChange(of: on) { if on && !Ringer.allowed { Ringer.ask() } }
        .task { while !Task.isCancelled { allowed = Ringer.allowed; try? await Task.sleep(for: .seconds(1)) } }
        if on && auto && !allowed {
            LabeledContent {
                Button("Allow…") { NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility")!) }
            } label: {
                Text("Alapia can't press Accept yet")
                Text("Turn on Alapia under Privacy & Security, Accessibility.")
            }
        } else if on && auto && Driver.outdated {
            DriverRow()
        } else if on && auto && deaf {
            LabeledContent { Button("Try Again") { deaf = false } } label: {
                Text("WhatsApp used your real microphone")
                Text("So I've stopped answering. During a call, open its audio menu and choose “Use system setting”.")
            }
        }
    }
}
