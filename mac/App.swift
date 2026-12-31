import SwiftUI

@main struct AlapiaApp: App {
    @NSApplicationDelegateAdaptor(Delegate.self) private var delegate
    private var engine: Engine { delegate.engine }
    private var calls: Calls { delegate.calls }

    init() {                                       // the engine asks for this if the app is ever cut off mid-call
        if CommandLine.arguments.contains("--restore-microphone") { Calls.restoreMic(); exit(0) }
    }

    var body: some Scene {
        Window("Alapia", id: "main") {
            Root().environment(engine).environment(calls).frame(minWidth: 420, minHeight: 560).background(Color.page)
        }
        .defaultSize(width: 480, height: 700)
        .windowStyle(.hiddenTitleBar)
        .windowToolbarStyle(.unified)
        .commands {
            CommandGroup(replacing: .newItem) {}
            CommandMenu("Conversation") {
                Button(engine.state.listening ? "Turn Off Microphone" : "Start Talking") { engine.toggle() }
                    .keyboardShortcut("t").disabled(!engine.state.loaded || engine.state.busy)
                Button("Interrupt") { engine.send("hush") }.keyboardShortcut(".").disabled(!engine.state.listening)
                Divider()
                Button("Clear Conversation") { engine.clear() }.keyboardShortcut("k").disabled(engine.me.lines.isEmpty)
            }
        }
        Settings { SettingsView().environment(engine) }
        MenuBarExtra("Alapia", systemImage: calls.live.isEmpty ? "waveform" : "waveform.circle.fill", isInserted: .constant(engine.state.settings.calls != "off")) {
            ForEach(calls.live) { c in Button("Take Over \(c.caller.name)") { calls.leave(c) } }
            ForEach(calls.waiting) { w in Button("Let the AI Talk in \(w.caller.name)") { calls.join(w) }.disabled(w.problem != nil) }
            if calls.live.isEmpty && calls.waiting.isEmpty { Text("Waiting for a call") }
            Divider()
            Button("Turn Off Call Answering") { engine.set("calls", "off") }
            Button("Quit Alapia") { NSApp.terminate(nil) }
        }
    }
}

@MainActor final class Delegate: NSObject, NSApplicationDelegate {
    let engine = Engine(), calls = Calls()
    func applicationDidFinishLaunching(_ n: Notification) { engine.launch(); calls.watch(engine) }
    func applicationShouldTerminateAfterLastWindowClosed(_ a: NSApplication) -> Bool { engine.state.settings.calls == "off" }
    func applicationWillTerminate(_ n: Notification) { calls.close(); engine.quit() }
}

struct Root: View {
    @Environment(Engine.self) private var engine
    @Environment(Calls.self) private var calls

    var body: some View {
        ZStack {
            if engine.languages.isEmpty && !engine.crashed { ProgressView().controlSize(.small) }
            else if engine.state.settings.ready || engine.crashed { Main().transition(.opacity) }
            else { Welcome().transition(.opacity) }
        }
        .animation(.smooth(duration: 0.4), value: engine.state.settings.ready)
        .alert("Alapia can't use the microphone", isPresented: Bindable(engine).micDenied) {
            Button("Open System Settings") {
                NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone")!)
            }
            Button("Not Now", role: .cancel) {}
        } message: { Text("Turn on Alapia under Privacy & Security, Microphone. Then press the button again.") }
    }
}

/// Two screens that run side by side: talking with your assistant, and the calls it is taking for you.
private struct Main: View {
    @Environment(Engine.self) private var engine
    @Environment(Calls.self) private var calls
    var body: some View {
        let busy = calls.live.count + calls.waiting.count
        Group { if calls.showing { CallsScreen() } else { Talk() } }
            .toolbar {
                ToolbarItem(placement: .navigation) { LanguageMenu() }
                ToolbarItem(placement: .principal) {
                    Picker("Screen", selection: Bindable(calls).showing) {
                        Text("Assistant").tag(false)
                        Text(busy == 0 ? "Calls" : "Calls (\(busy))").tag(true)
                    }
                    .pickerStyle(.segmented).labelsHidden().fixedSize()
                }
                ToolbarItem(placement: .primaryAction) { SettingsLink { Label("Settings", systemImage: "gearshape") }.help("Settings") }
            }
    }
}
