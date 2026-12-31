import SwiftUI

/// Your own conversation with the assistant.
struct Talk: View {
    @Environment(Engine.self) private var engine
    @Environment(\.openSettings) private var openSettings
    @AppStorage("settingsTab") private var tab = "language"
    private var s: Snapshot { engine.state }
    private var fresh: Bool { engine.me.lines.isEmpty && engine.me.partial.isEmpty }

    var body: some View {
        VStack(spacing: 0) {
            if fresh {
                VStack(spacing: 28) {
                    Ribbon(meter: engine.me.meter, on: s.listening, rest: 0.35).frame(height: 150)
                    VStack(spacing: 8) {
                        Text(s.listening ? "Go ahead, I'm listening" : "What's on your mind?")
                            .font(.system(size: 28, weight: .semibold, design: .rounded))
                        Text(s.listening ? "Interrupt whenever you like." : "Speak \(engine.language?.name ?? ""). Everything stays on this Mac.")
                            .font(.title3).foregroundStyle(.secondary)
                    }
                    .multilineTextAlignment(.center).padding(.horizontal, 32)
                    if engine.knowledge.isEmpty && !s.listening {
                        Button("Teach me about you", systemImage: "book") { tab = "knowledge"; openSettings() }.buttonStyle(.link)
                            .help("Tell the AI about you and your work, and what callers may hear")
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                Transcript(chat: engine.me)
                Ribbon(meter: engine.me.meter, on: s.listening).frame(height: 56).padding(.top, 4)
            }
            CallBanner()
            Notice()
            dock
        }
    }

    private var caption: String {
        if engine.crashed { return "Stopped" }
        if s.busy { return s.status }
        if !s.loaded { return "Not ready" }
        return s.listening ? engine.me.doing("you") : "Microphone off"
    }

    private var dock: some View {
        VStack(spacing: 14) {
            HStack(spacing: 6) {
                if s.busy { ProgressView().controlSize(.mini) }
                Text(caption).contentTransition(.opacity)
                if s.listening, let d = engine.me.delay { Text("· answered in \(d, specifier: "%.1f") s").foregroundStyle(.tertiary) }
            }
            .font(.callout).foregroundStyle(.secondary).monospacedDigit()
            .animation(.smooth(duration: 0.2), value: caption)
            HStack(spacing: 16) {
                Side("Interrupt", "hand.raised.fill", on: s.listening) { engine.send("hush") }
                Button { engine.toggle() } label: {
                    Label(s.listening ? "Stop" : "Start Talking", systemImage: s.listening ? "stop.fill" : "mic.fill")
                        .font(.system(size: 16, weight: .semibold)).foregroundStyle(Color.page)
                        .frame(width: 176, height: 50)
                        .background(Capsule().fill(s.listening ? Color.you : Color.other))
                        .contentShape(Capsule())
                }
                .buttonStyle(Press())
                .disabled(!s.loaded || s.busy)
                .opacity(!s.loaded || s.busy ? 0.4 : 1)
                .help(s.listening ? "Turn off microphone (⌘T)" : "Start talking (⌘T)")
                Menu {
                    Button("Copy Conversation") { engine.me.copy("You") }
                    Button("Clear Conversation") { engine.clear() }
                } label: { Image(systemName: "ellipsis").font(.system(size: 16, weight: .medium)).frame(width: 42, height: 42).contentShape(Circle()) }
                .menuStyle(.button).buttonStyle(.plain).menuIndicator(.hidden)
                .background(Circle().fill(Color.primary.opacity(0.06)))
                .disabled(engine.me.lines.isEmpty).opacity(engine.me.lines.isEmpty ? 0.35 : 1)
                .help("Copy or clear").accessibilityLabel("Copy or clear the conversation")
            }
        }
        .padding(.bottom, 24).padding(.top, 10)
    }
}

extension Chat {
    func doing(_ who: String) -> String { switch mode { case "speaking": "Speaking"; case "thinking": "Thinking"; default: "Listening to \(who)" } }
    func copy(_ who: String) {
        NSPasteboard.general.clearContents()
        NSPasteboard.general.setString(lines.map { "\($0.mine ? who : "AI"): \($0.text)" }.joined(separator: "\n"), forType: .string)
    }
}

/// What was said. Deliberately plain: a lazy stack with entry transitions and a bottom anchor once kept rearranging
/// itself forever and froze the app; a transcript is short enough to lay out in full.
struct Transcript: View {
    let chat: Chat
    var caller = false                             // name the speakers: neither of them is you
    var body: some View {
        GeometryReader { space in
            ScrollViewReader { proxy in
                ScrollView {
                    VStack(spacing: 14) {
                        ForEach(chat.lines) { Said(line: $0, name: !caller ? nil : $0.mine ? "Caller" : "AI") }
                        if !chat.partial.isEmpty { Said(line: Line(mine: true, text: chat.partial)).opacity(0.55) }
                        Color.clear.frame(height: 1).id("end")
                    }
                    .padding(.horizontal, 20).padding(.top, 12)
                    .frame(minHeight: space.size.height, alignment: .bottom)
                }
                .scrollIndicators(.never)
                .onAppear { proxy.scrollTo("end", anchor: .bottom) }
                .onChange(of: chat.lines) { proxy.scrollTo("end", anchor: .bottom) }
                .onChange(of: chat.partial.isEmpty) { proxy.scrollTo("end", anchor: .bottom) }
            }
        }
        .mask(LinearGradient(stops: [.init(color: .clear, location: 0), .init(color: .black, location: 0.04), .init(color: .black, location: 1)],
                             startPoint: .top, endPoint: .bottom))
    }
}

/// While you're on your own screen, a word about what's happening on the other one.
private struct CallBanner: View {
    @Environment(Engine.self) private var engine
    @Environment(Calls.self) private var calls
    var body: some View {
        Group {
            if let w = calls.waiting.first { bar("\(w.caller.name) is in a call", "Show") { calls.showing = true } }
            else if let c = calls.live.first {
                bar(calls.live.count == 1 ? "The AI is on a call in \(c.caller.name)" : "The AI is on \(calls.live.count) calls", "Show") { calls.showing = true }
            }
        }
        .padding(.horizontal, 20).padding(.bottom, 8)
    }
    private func bar(_ text: String, _ button: String, act: @escaping () -> Void) -> some View {
        HStack {
            Image(systemName: "phone.fill").foregroundStyle(Color.other)
            Text(text).fixedSize(horizontal: false, vertical: true).frame(maxWidth: .infinity, alignment: .leading)
            Button(button, action: act)
        }
        .font(.callout).padding(12).background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color.other.opacity(0.12)))
    }
}

struct Press: ButtonStyle {
    func makeBody(configuration c: Configuration) -> some View {
        c.label.scaleEffect(c.isPressed ? 0.94 : 1).animation(.snappy(duration: 0.15), value: c.isPressed)
    }
}

private struct Side: View {
    let title, icon: String, on: Bool, act: () -> Void
    init(_ t: String, _ i: String, on: Bool, act: @escaping () -> Void) { title = t; icon = i; self.on = on; self.act = act }
    var body: some View {
        Button(action: act) {
            Image(systemName: icon).font(.system(size: 16, weight: .medium)).frame(width: 42, height: 42)
                .background(Circle().fill(Color.primary.opacity(0.06))).contentShape(Circle())
        }
        .buttonStyle(Press()).disabled(!on).opacity(on ? 1 : 0.35).help(title).accessibilityLabel(title)
    }
}

private struct Said: View {
    let line: Line
    var name: String?
    var body: some View {
        VStack(alignment: line.mine ? .trailing : .leading, spacing: 3) {
            if let name { Text(name).font(.caption.weight(.medium)).foregroundStyle(line.mine ? Color.you : .other).padding(.horizontal, line.mine ? 4 : 12) }
            Text(line.text).font(.system(size: 16)).lineSpacing(3).textSelection(.enabled)
                .padding(.horizontal, line.mine ? 14 : 0).padding(.vertical, line.mine ? 9 : 0)
                .background { if line.mine { RoundedRectangle(cornerRadius: 16, style: .continuous).fill(Color.you.opacity(0.13)) } }
                .padding(.leading, line.mine ? 0 : 12)
                .overlay(alignment: .leading) { if !line.mine { Capsule().fill(Color.other).frame(width: 3) } }
            if !line.note.isEmpty { Text(line.note).font(.caption).foregroundStyle(.secondary) }
        }
        .frame(maxWidth: 440, alignment: line.mine ? .trailing : .leading)
        .frame(maxWidth: .infinity, alignment: line.mine ? .trailing : .leading)
        .padding(line.mine ? .leading : .trailing, 36)
    }
}

/// Problems and downloads, in the one place people look.
struct Notice: View {
    @Environment(Engine.self) private var engine
    var body: some View {
        let s = engine.state
        VStack(spacing: 8) {
            if engine.crashed {
                Banner("The voice engine stopped unexpectedly.", "Restart") { engine.launch() }
            } else if !s.error.isEmpty {
                Banner(s.error, s.loaded ? nil : "Try Again") { engine.send("retry") }
            }
            Downloads()
        }
        .padding(.horizontal, 20)
        .animation(.smooth(duration: 0.25), value: s.error)
        .animation(.smooth(duration: 0.25), value: s.jobs.count)
    }
}

struct Banner: View {
    let text: String, button: String?, act: () -> Void
    init(_ t: String, _ b: String?, act: @escaping () -> Void) { text = t; button = b; self.act = act }
    var body: some View {
        HStack(alignment: .firstTextBaseline) {
            Image(systemName: "exclamationmark.circle.fill").foregroundStyle(Color.you)
            Text(text).font(.callout).frame(maxWidth: .infinity, alignment: .leading).fixedSize(horizontal: false, vertical: true).textSelection(.enabled)
            if let button { Button(button, action: act) }
        }
        .padding(12).background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color.you.opacity(0.1)))
    }
}

struct Downloads: View {
    @Environment(Engine.self) private var engine
    var body: some View {
        ForEach(engine.state.jobs.sorted { $0.key > $1.key }, id: \.key) { _, job in
            VStack(alignment: .leading, spacing: 5) {
                HStack { Text(job.title); Spacer(); Text("\(Int(job.part * 100))% of \(size(job.total))").foregroundStyle(.secondary).monospacedDigit() }
                ProgressView(value: job.part).tint(.other)
            }
            .font(.callout)
        }
        if !engine.state.jobs.isEmpty && engine.state.settings.ready {
            Button("Cancel download") { engine.send("cancel") }.buttonStyle(.link)
        }
    }
}

struct LanguageMenu: View {
    @Environment(Engine.self) private var engine
    var body: some View {
        let s = engine.state
        Menu {
            ForEach(engine.languages.filter { s.haveLanguages.contains($0.id) }) { l in
                Toggle(isOn: Binding(get: { l.id == s.settings.language }, set: { _ in if l.id != s.settings.language { engine.change("language", l.id) } })) {
                    Text(l.native == l.name ? l.name : "\(l.native)  \(l.name)")
                }
            }
            Divider()
            SettingsLink { Text("Add a Language…") }
        } label: { Text(engine.language?.native ?? "Language").fontWeight(.medium) }
        .help("Conversation language").disabled(s.busy || !s.loaded || !s.calls.isEmpty)
    }
}
