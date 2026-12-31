import SwiftUI

/// First run: pick a language, pick an AI model, download both, go.
struct Welcome: View {
    @Environment(Engine.self) private var engine
    @State private var step = 0
    @State private var language = "en"
    @State private var model = ""
    private var s: Snapshot { engine.state }
    private var lang: Lang? { engine.languages.first { $0.id == language } }

    var body: some View {
        VStack(spacing: 0) {
            ZStack {
                switch step {
                case 0: languages
                case 1: models
                default: download
                }
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .transition(.opacity)
            footer
        }
        .animation(.smooth(duration: 0.3), value: step)
        .onAppear { language = s.settings.language; model = s.settings.model }
        .onChange(of: s.settings.model) { if model.isEmpty { model = s.settings.model } }
    }

    private func title(_ a: String, _ b: String) -> some View {
        VStack(spacing: 6) {
            Text(a).font(.system(size: 28, weight: .semibold, design: .rounded))
            Text(b).foregroundStyle(.secondary)
        }
        .multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true).padding(.horizontal, 32)
    }

    private var languages: some View {
        VStack(spacing: 16) {
            Ribbon(meter: engine.me.meter, on: true, rest: 0.75).frame(height: 64)
            title("Which language will you speak?", "You can add more later in Settings.")
            LanguageList(selection: $language)
        }
    }

    private var models: some View {
        VStack(spacing: 20) {
            title("Choose the AI that answers", "It runs on this Mac, so your conversations stay private.").padding(.top, 40)
            VStack(spacing: 8) {
                ForEach(s.models.filter { !$0.detail.hasPrefix("Not") && $0.bytes > 0 }) { m in
                    Row(on: model == m.id) { model = m.id } content: {
                        VStack(alignment: .leading, spacing: 2) {
                            HStack(spacing: 6) {
                                Text(m.name).fontWeight(.medium)
                                if m.id == s.recommended { Text("Suggested for this Mac").font(.caption).foregroundStyle(Color.other) }
                            }
                            Text(m.detail).font(.callout).foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
                        }
                        Spacer()
                        Text(m.installed ? "Ready" : size(m.bytes)).font(.callout).foregroundStyle(.secondary)
                    }
                }
            }
            .padding(.horizontal, 24)
            Spacer()
        }
    }

    private var download: some View {
        VStack(spacing: 24) {
            Spacer()
            Ribbon(meter: engine.me.meter, on: s.busy, rest: 0.6).frame(height: 110)
            title(s.busy ? (s.jobs.isEmpty ? "Almost there" : "Downloading \(lang?.name ?? "")") : "That didn't finish",
                  s.busy ? (s.jobs.isEmpty ? s.status : "You only need to do this once.") : "What's already downloaded is kept.")
            VStack(spacing: 14) {
                Downloads()
                if !s.busy && !s.error.isEmpty { Banner(s.error, nil) {} }
            }
            .padding(.horizontal, 32)
            Spacer()
        }
    }

    private var footer: some View {
        HStack {
            if step > 0 { Button(s.busy && step == 2 ? "Cancel" : "Back") { if s.busy && step == 2 { engine.send("cancel") }; step -= 1 } }
            Spacer()
            if step == 0 {
                Button("Continue") { step = 1 }.keyboardShortcut(.defaultAction)
            } else if step == 1 || !s.busy {
                Button(step > 1 ? "Try Again" : total.isEmpty ? "Continue" : "Download \(total)") { step = 2; engine.send("setup", ["language": language, "model": model]) }
                    .keyboardShortcut(.defaultAction).disabled(s.busy || model.isEmpty)
            }
        }
        .controlSize(.large).buttonStyle(.bordered).tint(.other).padding(20)
    }

    private var total: String {
        let m = s.models.first { $0.id == model }
        return size((s.haveLanguages.contains(language) ? 0 : lang?.bytes ?? 0) + (m?.installed == true ? 0 : m?.bytes ?? 0))
    }
}

struct Row<Content: View>: View {
    let on: Bool, act: () -> Void
    @ViewBuilder let content: Content
    var body: some View {
        Button(action: act) {
            HStack(spacing: 10) { content }.padding(.horizontal, 14).padding(.vertical, 10)
                .background(RoundedRectangle(cornerRadius: 12, style: .continuous).fill(on ? Color.other.opacity(0.13) : Color.raised))
                .overlay(RoundedRectangle(cornerRadius: 12, style: .continuous).strokeBorder(on ? Color.other : Color.primary.opacity(0.07), lineWidth: on ? 1.5 : 1))
                .contentShape(RoundedRectangle(cornerRadius: 12))
        }
        .buttonStyle(.plain).accessibilityAddTraits(on ? .isSelected : [])
    }
}

struct LanguageList: View {
    @Environment(Engine.self) private var engine
    @Binding var selection: String
    @State private var search = ""
    private var found: [Lang] {
        search.isEmpty ? engine.languages : engine.languages.filter { "\($0.name) \($0.native) \($0.id)".localizedStandardContains(search) }
    }
    var body: some View {
        VStack(spacing: 10) {
            TextField("Search languages", text: $search).textFieldStyle(.roundedBorder).controlSize(.large).padding(.horizontal, 24)
            ScrollViewReader { proxy in
                ScrollView {
                    LazyVGrid(columns: [GridItem(.adaptive(minimum: 170), spacing: 8)], spacing: 8) {
                        ForEach(found) { l in
                            Row(on: selection == l.id) { selection = l.id } content: {
                                VStack(alignment: .leading, spacing: 1) {
                                    Text(l.native).fontWeight(.medium).lineLimit(1)
                                    Text(l.basic ? "\(l.name) · basic" : l.name).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                                }
                                Spacer(minLength: 0)
                                if engine.state.haveLanguages.contains(l.id) { Image(systemName: "checkmark.circle").foregroundStyle(.secondary).help("Downloaded") }
                            }
                            .id(l.id)
                            .help("\(l.name), \(size(l.bytes))" + (l.basic ? ". Understands speech less accurately than the others." : ""))
                        }
                    }
                    .padding(.horizontal, 24).padding(.vertical, 4)
                }
                .onAppear { proxy.scrollTo(selection, anchor: .center) }
            }
            if found.isEmpty { Text("No language matches “\(search)”.").foregroundStyle(.secondary).padding(.bottom) }
        }
    }
}
