import AppKit
import SwiftUI

/// Our virtual microphone, a small file macOS loads into its sound service. Only an administrator can put it there.
enum Driver {
    static let place = "/Library/Audio/Plug-Ins/HAL/AlapiaAudio.driver"
    static let ours = Bundle.main.resourceURL!.appending(path: "AlapiaAudio.driver").path
    private static func version(_ p: String) -> Int { (NSDictionary(contentsOfFile: p + "/Contents/Info.plist")?["CFBundleVersion"] as? String).flatMap { Int($0) } ?? 0 }
    static var installed: Bool { version(place) > 0 }
    static var outdated: Bool { installed && version(place) < version(ours) }
    /// It's in place, but the sound service hasn't picked it up.
    static var asleep: Bool { installed && Sound.device("AlapiaMic_UID") == nil }

    /// macOS asks for the password itself. False if that was cancelled or didn't work.
    static func change(install: Bool) async -> Bool {
        let copy = "/bin/mkdir -p /Library/Audio/Plug-Ins/HAL && /bin/rm -rf \(place)" + (install ? " && /bin/cp -R \" & quoted form of (item 1 of argv) & \" \(place) && /usr/sbin/chown -R root:wheel \(place) && /bin/chmod -R go-w \(place)" : "")
        let script = "on run argv\ndo shell script \"\(copy) && /usr/bin/killall coreaudiod\" with prompt \"Alapia wants to \(install ? "install" : "remove") its microphone.\" with administrator privileges\nend run"
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/osascript"); p.arguments = ["-e", script, ours]
        p.standardError = FileHandle.nullDevice; p.standardOutput = FileHandle.nullDevice
        return await withCheckedContinuation { done in
            p.terminationHandler = { done.resume(returning: $0.terminationStatus == 0) }
            do { try p.run() } catch { p.terminationHandler = nil; done.resume(returning: false) }
        }
    }
    /// Everything that was connected to the old sound service has to connect again: start afresh.
    @MainActor static func reopen() {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/bin/sh")
        p.arguments = ["-c", "while kill -0 $1 2>/dev/null; do sleep 0.2; done; sleep 1; open \"$2\"", "sh", String(getpid()), Bundle.main.bundlePath]
        try? p.run()
        NSApp.terminate(nil)
    }
}

struct DriverRow: View {
    @Environment(Engine.self) private var engine
    @State private var ask: Bool?                  // true to install, false to remove
    @State private var working = false
    @State private var failed = false
    var body: some View {
        let busy = working || engine.state.listening || !engine.state.calls.isEmpty
        LabeledContent {
            HStack {
                if working { ProgressView().controlSize(.small) }
                if Driver.installed { Button("Remove") { ask = false } }
                if !Driver.installed || Driver.outdated || Driver.asleep { Button(!Driver.installed ? "Install…" : Driver.outdated ? "Update…" : "Repair…") { ask = true } }
            }
            .disabled(busy)
        } label: {
            Text("Alapia microphone")
            Text(failed ? "Nothing was changed." : Driver.asleep ? "Installed, but your Mac isn't showing it." : Driver.outdated ? "A newer version is ready."
                 : Driver.installed ? "Installed. It carries the AI's voice into your calls."
                 : engine.state.cable ? "Using BlackHole for now. This replaces it, with nothing to set up." : "Lets the AI talk in your calls, in any app.")
        }
        .confirmationDialog(ask == false ? "Remove the Alapia microphone?" : "Install the Alapia microphone?", isPresented: Binding(get: { ask != nil }, set: { if !$0 { ask = nil } }), presenting: ask) { install in
            Button(install ? "Continue" : "Remove", role: install ? nil : .destructive) { run(install) }
        } message: { install in
            Text("Your Mac asks for your password. All sound stops for a second or two, and Alapia reopens." + (install ? "" : " Without it, the AI can't take calls."))
        }
    }
    private func run(_ install: Bool) {
        working = true; failed = false
        Task {
            if await Driver.change(install: install) { Driver.reopen() } else { failed = true }
            working = false
        }
    }
}
