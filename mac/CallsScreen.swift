import SwiftUI

/// The calls the AI is taking for you, each with its own conversation, and the ones it took before.
struct CallsScreen: View {
    @Environment(Engine.self) private var engine
    @Environment(Calls.self) private var calls
    @State private var past: [Past] = []
    @State private var reading: Past?
    @State private var find = ""
    @State private var clearing = false

    var body: some View {
        VStack(spacing: 0) {
            if !calls.waiting.isEmpty || !calls.live.isEmpty {
                VStack(spacing: 6) {
                    ForEach(calls.waiting) { WaitingRow(call: $0) }
                    ForEach(calls.live) { c in CallRow(call: c) { reading = nil; calls.picked = c.id } }
                }
                .padding(.horizontal, 16).padding(.top, 8).padding(.bottom, 4)
            }
            if let p = reading {
                header(p.name, "\(p.date.formatted(date: .abbreviated, time: .shortened)) · \(p.length)", icon: AppIcon(name: p.name)) { reading = nil } more: {
                    Button("Copy Conversation", systemImage: "doc.on.doc") { p.chat.copy("Caller") }
                    Button("Delete Call", systemImage: "trash") { remove([p]) }
                }
                if p.said.isEmpty { Text("Nobody spoke on this call.").foregroundStyle(.secondary).frame(maxHeight: .infinity) }
                else { Transcript(chat: p.chat, caller: true).id(p.id).padding(.bottom, 12) }
            } else if let c = calls.shown {
                if c.ended != nil { header(c.caller.name, "Call ended. Saved in Past Calls.", icon: AppIcon(family: c.caller.family, name: c.caller.name)) { calls.done() } more: {} }
                Transcript(chat: c.chat, caller: true).id(c.id)
                if c.ended == nil { dock(c).id(c.id + "dock") }
            } else { resting }
            Notice().padding(.bottom, 8)
        }
        .task(id: calls.saved) {
            if calls.saved > 0 { try? await Task.sleep(for: .seconds(0.5)) }       // the last words may still be on their way to disk
            await load()
        }
    }

    private func load() async {
        let home = engine.home
        past = await Task.detached { Past.all(in: home) }.value
    }

    /// Goes to the Trash, so a slip can be undone.
    private func remove(_ which: [Past]) {
        if let r = reading, which.contains(where: { $0.id == r.id }) { reading = nil }
        NSWorkspace.shared.recycle(which.map(\.id)) { _, error in
            Task { @MainActor in
                if error != nil { engine.state.error = "Some calls couldn't be deleted." }
                await load()
            }
        }
        past.removeAll { p in which.contains { $0.id == p.id } }
    }

    private func header(_ title: String, _ detail: String, icon: AppIcon, back: @escaping () -> Void, @ViewBuilder more: () -> some View) -> some View {
        HStack(spacing: 10) {
            Button(action: back) { Image(systemName: "chevron.left").font(.system(size: 14, weight: .semibold)).frame(width: 30, height: 30).contentShape(Rectangle()) }
                .buttonStyle(.plain).help("Back to past calls").accessibilityLabel("Back to past calls")
            icon
            VStack(alignment: .leading, spacing: 1) { Text(title).fontWeight(.semibold); Text(detail).font(.callout).foregroundStyle(.secondary) }
            Spacer()
            HStack(spacing: 14) { more() }.labelStyle(.iconOnly).buttonStyle(.borderless)
        }
        .padding(.horizontal, 16).padding(.vertical, 10)
        .overlay(alignment: .bottom) { Divider() }
    }

    /// No call on screen: how calls are handled, and what was said in earlier ones.
    private var resting: some View {
        VStack(spacing: 0) {
            status.padding(.horizontal, 16).padding(.top, 12)
            if past.isEmpty { howTo } else { history }
        }
        .frame(maxWidth: 640).frame(maxWidth: .infinity, maxHeight: .infinity)
    }

    private var status: some View {
        let s = engine.state, mode = s.settings.calls
        return VStack(alignment: .leading, spacing: 12) {
          HStack(spacing: 12) {
            Image(systemName: mode == "off" ? "phone.down.fill" : "phone.fill").font(.system(size: 15, weight: .semibold))
                .foregroundStyle(mode == "off" ? Color.secondary : Color.page).frame(width: 36, height: 36)
                .background(Circle().fill(mode == "off" ? Color.primary.opacity(0.08) : Color.other))
            VStack(alignment: .leading, spacing: 2) {
                Text(mode == "off" ? "Not taking calls" : "Waiting for a call").fontWeight(.semibold)
                Text(!s.cable ? "Needs the Alapia microphone" : mode == "off" ? "Choose what happens when a call starts" : mode == "ask" ? "I'll ask you once you've answered" : "Answer it, and the AI takes over")
                    .font(.callout).foregroundStyle(.secondary)
            }
            Spacer(minLength: 8)
            if s.cable {
                Picker("When a call starts", selection: Binding(get: { mode }, set: { engine.set("calls", $0) })) {
                    Text("Do nothing").tag("off")
                    Text("Ask me").tag("ask")
                    Text("AI takes over").tag("auto")
                }
                .labelsHidden().fixedSize()
            } else { SettingsLink { Text("Set Up") }.simultaneousGesture(TapGesture().onEnded { UserDefaults.standard.set("calls", forKey: "settingsTab") }) }
          }
          if s.cable && mode == "auto" { Divider(); AnswerRow() }
        }
        .padding(12).background(RoundedRectangle(cornerRadius: 14, style: .continuous).fill(Color.raised).shadow(color: .black.opacity(0.06), radius: 4, y: 1))
    }

    private var howTo: some View {
        VStack(spacing: 22) {
            Text("Let the AI take your calls").font(.system(size: 26, weight: .semibold, design: .rounded))
            VStack(alignment: .leading, spacing: 14) {
                step("phone.arrow.down.left", "Answer as usual", "In WhatsApp, Slack, Meet or any other app.")
                step("waveform", "The AI talks for you", "The call goes silent on your side.")
                step("text.bubble", "Read along here", "Every call is saved, so you can check it later.")
            }
            Button("Use Speakers Instead") { calls.joinRoom() }.buttonStyle(.link).disabled(engine.state.busy || !engine.state.loaded)
                .help("For apps that can't be connected. The call plays out loud and the AI talks through the room.")
        }
        .padding(28).frame(maxHeight: .infinity)
    }
    private func step(_ icon: String, _ title: String, _ text: String) -> some View {
        HStack(spacing: 14) {
            Image(systemName: icon).font(.system(size: 18)).foregroundStyle(Color.other).frame(width: 28)
            VStack(alignment: .leading, spacing: 2) { Text(title).fontWeight(.medium); Text(text).foregroundStyle(.secondary) }
        }
        .accessibilityElement(children: .combine)
    }

    private var history: some View {
        let found = find.isEmpty ? past : past.filter { $0.name.localizedCaseInsensitiveContains(find) || $0.text.localizedCaseInsensitiveContains(find) }
        let days = Dictionary(grouping: found) { Calendar.current.startOfDay(for: $0.date) }.sorted { $0.key > $1.key }
        let empty = past.filter { !$0.said.contains(where: \.mine) }
        return VStack(spacing: 0) {
            HStack(spacing: 10) {
                Text("Past Calls").font(.title3.weight(.semibold))
                Text("\(past.count)").foregroundStyle(.secondary).monospacedDigit()
                Spacer()
                TextField("Search", text: $find).textFieldStyle(.roundedBorder).frame(width: 150)
                Menu {
                    Button("Use Speakers for a Call") { calls.joinRoom() }.disabled(engine.state.busy || !engine.state.loaded)
                    Button("Show Files in Finder") { NSWorkspace.shared.open(URL(fileURLWithPath: engine.home).appending(path: "calls")) }
                    Divider()
                    if !empty.isEmpty { Button("Delete \(empty.count) Where the Caller Said Nothing") { remove(empty) } }
                    Button("Delete All Calls…", role: .destructive) { clearing = true }
                } label: { Image(systemName: "ellipsis.circle").font(.system(size: 16)) }
                .menuStyle(.button).buttonStyle(.borderless).menuIndicator(.hidden).fixedSize().help("More").accessibilityLabel("More")
            }
            .padding(.horizontal, 20).padding(.top, 20).padding(.bottom, 6)
            List {
                ForEach(days, id: \.key) { day, list in
                    Section(Self.title(day)) {
                        ForEach(list) { p in
                            PastRow(call: p, open: { reading = p }, delete: { remove([p]) })
                                .listRowSeparator(.hidden).listRowInsets(EdgeInsets(top: 1, leading: 0, bottom: 1, trailing: 0))
                        }
                    }
                }
            }
            .listStyle(.inset).scrollContentBackground(.hidden)
            .overlay { if found.isEmpty { Text("No calls match “\(find)”").foregroundStyle(.secondary) } }
        }
        .confirmationDialog("Delete all \(past.count) calls?", isPresented: $clearing) {
            Button("Delete All", role: .destructive) { find = ""; remove(past) }
        } message: { Text("The conversations move to the Trash.") }
    }
    private static func title(_ d: Date) -> String {
        Calendar.current.isDateInToday(d) ? "Today" : Calendar.current.isDateInYesterday(d) ? "Yesterday" : d.formatted(.dateTime.weekday(.wide).day().month(.wide))
    }

    private func dock(_ c: OnCall) -> some View {
        VStack(spacing: 10) {
            Ribbon(meter: c.chat.meter, on: true).frame(height: 64)
            Text(c.silent ? "Can't hear \(c.caller.name). Allow Alapia under Privacy & Security, Screen & System Audio Recording." : c.chat.doing("the caller"))
                .font(.callout).foregroundStyle(.secondary).multilineTextAlignment(.center).padding(.horizontal, 20)
            HStack(spacing: 12) {
                Button("Interrupt") { engine.send("hush", ["line": c.id]) }
                Button(c.cable == nil ? "Stop the AI" : "Take Over") { calls.leave(c) }.buttonStyle(.borderedProminent).tint(.you)
                    .help("The AI stops, and the caller hears you again")
            }
            .controlSize(.large)
        }
        .padding(.bottom, 16)
    }
}

/// An app's own icon. Finished calls only remember its name.
private struct AppIcon: View {
    var family = "", name = ""
    private static var cache: [String: NSImage] = [:]
    private var image: NSImage? {
        if let i = Self.cache[family + name] { return i }
        let found = NSWorkspace.shared.urlForApplication(withBundleIdentifier: family)?.path
            ?? ["/Applications", "/System/Applications", NSHomeDirectory() + "/Applications"].map { "\($0)/\(name).app" }.first { FileManager.default.fileExists(atPath: $0) }
        guard let found else { return nil }
        let i = NSWorkspace.shared.icon(forFile: found)
        Self.cache[family + name] = i
        return i
    }
    var body: some View {
        Group {
            if let image { Image(nsImage: image).resizable() }
            else {
                Image(systemName: name == "Speakers" ? "speaker.wave.2.fill" : "phone.fill").font(.system(size: 12)).foregroundStyle(Color.other)
                    .frame(width: 26, height: 26).background(Circle().fill(Color.other.opacity(0.14)))
            }
        }
        .frame(width: 30, height: 30).accessibilityHidden(true)
    }
}

private struct WaitingRow: View {
    @Environment(Engine.self) private var engine
    @Environment(Calls.self) private var calls
    let call: Waiting
    var body: some View {
        HStack(spacing: 10) {
            AppIcon(family: call.caller.family, name: call.caller.name)
            VStack(alignment: .leading, spacing: 2) {
                Text(call.caller.name).fontWeight(.medium)
                Text(call.problem ?? "In a call with you").font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            if call.problem == nil { Button("Let the AI Talk") { calls.join(call) }.buttonStyle(.borderedProminent).tint(.other).disabled(engine.state.busy) }
        }
        .padding(10).background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(Color.other.opacity(0.12)))
    }
}

private struct CallRow: View {
    @Environment(Calls.self) private var calls
    let call: OnCall, open: () -> Void
    var body: some View {
        Button(action: open) {
            HStack(spacing: 10) {
                AppIcon(family: call.caller.family, name: call.caller.name)
                Text(call.caller.name).fontWeight(.medium)
                Spacer()
                Circle().fill(Color.other).frame(width: 7, height: 7)
                Text(call.started, style: .timer).foregroundStyle(.secondary).monospacedDigit()
            }
            .font(.callout).padding(.horizontal, 10).padding(.vertical, 7)
            .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color.primary.opacity(calls.shown?.id == call.id ? 0.08 : 0.03)))
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain).accessibilityLabel("\(call.caller.name), the AI is talking")
    }
}

/// A finished call, read back from its transcript: "2026-12-31 20.47.59 WhatsApp.txt".
struct Past: Identifiable, Sendable {
    let id: URL, name: String, date: Date, text: String, said: [(mine: Bool, text: String)], seconds: Int

    @MainActor var chat: Chat { let c = Chat(); c.lines = said.map { Line(mine: $0.mine, text: $0.text) }; return c }
    var length: String { seconds < 60 ? "\(seconds) s" : "\(seconds / 60) min \(seconds % 60) s" }
    var preview: String { said.first { $0.mine }?.text ?? "The caller said nothing" }

    static func all(in home: String) -> [Past] {
        let dir = URL(fileURLWithPath: home).appending(path: "calls")
        let files = (try? FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil)) ?? []
        let day = DateFormatter(); day.locale = Locale(identifier: "en_US_POSIX"); day.dateFormat = "yyyy-MM-dd HH.mm.ss"
        return files.filter { $0.pathExtension == "txt" }.sorted { $0.lastPathComponent > $1.lastPathComponent }.prefix(500).compactMap { u in
            let title = u.deletingPathExtension().lastPathComponent
            guard let date = day.date(from: String(title.prefix(19))), let text = try? String(contentsOf: u, encoding: .utf8) else { return nil }
            var said: [(mine: Bool, text: String)] = [], last = ""
            for l in text.split(separator: "\n") {
                let mine = l.dropFirst(9).hasPrefix("Caller: ")
                guard mine || l.dropFirst(9).hasPrefix("AI: ") else { continue }
                last = String(l.prefix(8))
                let words = String(l.dropFirst(mine ? 17 : 13))
                if !mine, let i = said.indices.last, !said[i].mine { said[i].text += " " + words } else { said.append((mine, words)) }
            }
            let end = day.date(from: title.prefix(11) + last.replacingOccurrences(of: ":", with: ".")) ?? date
            let long = Int(end.timeIntervalSince(date)), name = title.dropFirst(20)
            return Past(id: u, name: name.isEmpty ? "Speakers" : String(name), date: date, text: text, said: said, seconds: long < 0 ? long + 86400 : long)
        }
    }
}

private struct PastRow: View {
    let call: Past, open: () -> Void, delete: () -> Void
    @State private var over = false
    var body: some View {
        HStack(spacing: 12) {
            Button(action: open) {
                HStack(spacing: 12) {
                    AppIcon(name: call.name)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(call.name).fontWeight(.medium)
                        Text(call.preview).foregroundStyle(.secondary).lineLimit(1)
                    }
                    Spacer(minLength: 8)
                    VStack(alignment: .trailing, spacing: 2) {
                        Text(call.date, format: .dateTime.hour().minute())
                        Text(call.length)
                    }
                    .font(.callout).foregroundStyle(.secondary).monospacedDigit()
                }
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            Button(action: delete) { Image(systemName: "trash").frame(width: 24, height: 24).contentShape(Rectangle()) }
                .buttonStyle(.plain).foregroundStyle(over ? Color.you : Color.secondary.opacity(0.5))
                .help("Delete this call").accessibilityLabel("Delete this call")
        }
        .padding(.horizontal, 10).padding(.vertical, 8)
        .background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color.primary.opacity(over ? 0.06 : 0)))
        .onHover { over = $0 }
        .swipeActions { Button("Delete", role: .destructive, action: delete) }
        .contextMenu {
            Button("Open", action: open)
            Button("Copy Conversation") { call.chat.copy("Caller") }
            Button("Show in Finder") { NSWorkspace.shared.activateFileViewerSelecting([call.id]) }
            Divider()
            Button("Delete", role: .destructive, action: delete)
        }
    }
}
