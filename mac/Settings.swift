import SwiftUI

struct SettingsView: View {
    @Environment(Engine.self) private var engine
    @AppStorage("settingsTab") private var tab = "language"
    var body: some View {
        TabView(selection: $tab) {
            LanguageTab().tabItem { Label("Language", systemImage: "globe") }.tag("language")
            VoiceTab().tabItem { Label("Voice & AI", systemImage: "waveform") }.tag("voice")
            KnowledgeTab().tabItem { Label("Knowledge", systemImage: "book") }.tag("knowledge")
            ListenTab().tabItem { Label("Listening", systemImage: "ear") }.tag("listening")
            CallsTab().tabItem { Label("Calls", systemImage: "phone") }.tag("calls")
            StorageTab().tabItem { Label("Storage", systemImage: "internaldrive") }.tag("storage")
        }
        .frame(width: 560, height: 540)
        .tint(.other)
        .disabled(!engine.state.settings.ready)
        .overlay { if !engine.state.settings.ready { Text("Finish the welcome steps first.").foregroundStyle(.secondary) } }
    }
}

private struct LanguageTab: View {
    @Environment(Engine.self) private var engine
    @State private var pick = "en"
    var body: some View {
        let s = engine.state, l = engine.languages.first { $0.id == pick }
        VStack(spacing: 12) {
            LanguageList(selection: $pick).padding(.top, 16)
            Notice()
            HStack {
                Text(pick == s.settings.language ? "Speaking \(l?.name ?? "") now" : s.haveLanguages.contains(pick) ? "Downloaded" : "Downloads \(size(l?.bytes ?? 0))")
                    .foregroundStyle(.secondary)
                Spacer()
                Button(s.haveLanguages.contains(pick) ? "Switch to \(l?.name ?? "")" : "Download and Switch") { engine.change("language", pick) }
                    .buttonStyle(.borderedProminent).disabled(pick == s.settings.language || s.busy || !s.loaded || !s.calls.isEmpty)
            }
            .padding(.horizontal, 24).padding(.bottom, 16)
        }
        .onAppear { pick = s.settings.language }
    }
}

/// A choice that may need downloading first; says so before you commit.
private struct Pick: View {
    @Environment(Engine.self) private var engine
    let title, key, value: String, options: [Choice]
    @State private var ask: Choice?
    var body: some View {
        Picker(title, selection: Binding(get: { value }, set: { new in
            guard new != value, let c = options.first(where: { $0.id == new }) else { return }
            if c.installed { engine.change(key, new) } else { ask = c }
        })) {
            ForEach(options) { c in
                Text(c.name + (c.detail.isEmpty ? "" : " · \(c.detail)") + (c.installed ? "" : " · \(size(c.bytes))")).tag(c.id)
            }
        }
        .disabled(engine.state.busy || !engine.state.loaded || !engine.state.calls.isEmpty)
        .confirmationDialog("Download \(ask?.name ?? "")?", isPresented: Binding(get: { ask != nil }, set: { if !$0 { ask = nil } }), presenting: ask) { c in
            Button("Download \(size(c.bytes))") { engine.change(key, c.id) }
        } message: { c in
            Text(c.expressive == true ? "Expressive voices sound the most natural. They use about 1.3 GB more memory while in use." : c.detail)
        }
    }
}

private struct VoiceTab: View {
    @Environment(Engine.self) private var engine
    @State private var speed = 1.0
    var body: some View {
        let s = engine.state
        Form {
            Section("Voice") {
                Pick(title: "Voice", key: "voice", value: s.settings.voice, options: s.voices)
                if !s.script.isEmpty { MyVoiceRow() }
                LabeledContent("Speed") {
                    Slider(value: $speed, in: 0.6...1.6, label: { Text("Speaking speed") }, minimumValueLabel: { Text("Slow") },
                           maximumValueLabel: { Text("Fast") }, onEditingChanged: { if !$0 { engine.set("speed", speed) } }).labelsHidden()
                }
                Button("Play a Sample") { engine.send("preview") }.disabled(s.listening || s.busy || !s.loaded)
            }
            Section {
                Pick(title: "AI model", key: "model", value: s.settings.model, options: s.models)
            } header: { Text("AI") } footer: { Text("Bigger models answer better and use more memory.").foregroundStyle(.secondary) }
            Section {
                Pick(title: "Speech recognition", key: "asr", value: s.settings.asr, options: s.asrChoices)
            } header: { Text("Understanding you") } footer: { Notice().padding(.horizontal, -20) }
            Section("Right now") {
                LabeledContent("Alapia", value: engine.usage.map { "\($0.cpu)% CPU · \($0.mb) MB" } ?? "Measuring…")
                LabeledContent("AI model in memory", value: engine.usage.map { $0.modelMb == 0 ? "Not loaded" : String(format: "%.1f GB", Double($0.modelMb) / 1024) } ?? "Measuring…")
            }
        }
        .formStyle(.grouped)
        .onAppear { speed = s.settings.speed; engine.send("usage", ["on": true]) }
        .onDisappear { engine.send("usage", ["on": false]) }
    }
}

private struct ListenTab: View {
    @Environment(Engine.self) private var engine
    @State private var pause = 0.5
    var body: some View {
        let s = engine.state.settings
        Form {
            Section {
                LabeledContent("Wait before answering") {
                    HStack {
                        Slider(value: $pause, in: 0.3...1.5) { if !$0 { engine.set("pause", pause) } }.accessibilityLabel("Seconds of silence before answering")
                        Text("\(pause, specifier: "%.1f") s").monospacedDigit().foregroundStyle(.secondary).frame(width: 40, alignment: .trailing)
                    }
                }
            } footer: { Text("Raise this if you get answered before you finish a sentence.").foregroundStyle(.secondary) }
            Section {
                Picker("I'm using", selection: Binding(get: { s.echo }, set: { engine.set("echo", $0) })) {
                    Text("Speakers").tag("cancel")
                    Text("Headphones").tag("headphones")
                    Text("Speakers, no interrupting").tag("mute")
                }
                .pickerStyle(.radioGroup)
            } footer: {
                Text("With speakers, Alapia removes its own voice from what the microphone hears. If it still interrupts itself, choose the last option.")
                    .foregroundStyle(.secondary)
            }
        }
        .formStyle(.grouped).onAppear { pause = s.pause }
    }
}

private struct StorageTab: View {
    @Environment(Engine.self) private var engine
    @State private var drop: Stored?
    private func name(_ x: Stored) -> String { x.title }
    var body: some View {
        let s = engine.state
        Form {
            Section {
                ForEach(s.storage) { x in
                    LabeledContent {
                        HStack {
                            Text(size(x.bytes)).monospacedDigit()
                            Button { drop = x } label: { Image(systemName: "trash") }.buttonStyle(.borderless).help("Delete")
                                .accessibilityLabel("Delete \(name(x))")
                                .disabled(s.busy || x.id == s.settings.asr || s.settings.voice.contains(x.id))
                        }
                    } label: { Text(name(x)); Text(x.kind == "asr" ? "Speech recognition" : "Voice") }
                }
            } header: { Text("Speech files · \(size(s.storage.reduce(0) { $0 + $1.bytes }))") }
              footer: { Text("The ones in use can't be deleted.").foregroundStyle(.secondary) }
            Section { Button("Show Files in Finder") { NSWorkspace.shared.open(URL(fileURLWithPath: engine.home)) } }
        }
        .formStyle(.grouped)
        .confirmationDialog("Delete \(drop.map(name) ?? "")?", isPresented: Binding(get: { drop != nil }, set: { if !$0 { drop = nil } }), presenting: drop) { x in
            Button("Delete", role: .destructive) { engine.send("remove", ["type": x.kind, "id": x.id]) }
        } message: { _ in Text("You can download it again later.") }
    }
}

private struct CallsTab: View {
    @Environment(Engine.self) private var engine
    @State private var notes = ""
    @State private var greeting = ""
    var body: some View {
        let s = engine.state
        Form {
            Section {
                WhenPicker()
                AnswerRow()
                Toggle(isOn: Binding(get: { s.settings.callAloud }, set: { engine.set("call_aloud", $0) })) {
                    Text("Let me hear the call")
                    Text("When off, you only see the conversation. Changes apply from the next call.")
                }
            }
            Section {
                TextField("What it may tell callers", text: $notes, prompt: Text("I'm in a meeting until five. Take a message."), axis: .vertical).lineLimit(2...4)
                TextField("Greeting", text: $greeting, axis: .vertical).lineLimit(2...4)
            } footer: { Text("It speaks \(engine.language?.name ?? ""), is told never to hide that it's an AI, and saves a transcript.").foregroundStyle(.secondary) }
            Section { DriverRow() } footer: {
                Text("Leave each app's microphone on Default. While calls are on, your Mac's microphone shows as Alapia, and your voice passes through it as usual.").foregroundStyle(.secondary)
            }
        }
        .formStyle(.grouped)
        .onAppear { notes = s.settings.callNotes; greeting = s.settings.callGreeting }
        .onDisappear(perform: save)
        .task(id: notes + greeting) { if (try? await Task.sleep(for: .seconds(0.7))) != nil { save() } }
    }
    private func save() {
        let p = engine.state.settings
        if notes != p.callNotes { engine.set("call_notes", notes) }
        if greeting != p.callGreeting { engine.set("call_greeting", greeting) }
    }
}

struct WhenPicker: View {
    @Environment(Engine.self) private var engine
    var body: some View {
        Picker(selection: Binding(get: { engine.state.settings.calls }, set: { engine.set("calls", $0) })) {
            Text("Do nothing").tag("off")
            Text("Ask me").tag("ask")
            Text("The AI takes over").tag("auto")
        } label: {
            Text("When a call starts")
            Text("In any app: WhatsApp, Slack, Google Meet, Zoom and others.")
        }
        .disabled(!engine.state.cable)
    }
}
