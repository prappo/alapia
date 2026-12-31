import SwiftUI

/// Under the voice list: add, redo or delete a copy of your own voice.
struct MyVoiceRow: View {
    @Environment(Engine.self) private var engine
    @State private var adding = false
    @State private var drop = false
    var body: some View {
        let s = engine.state, free = !s.busy && s.loaded && !s.listening && s.calls.isEmpty
        LabeledContent {
            HStack {
                if s.myVoice { Button("Delete", role: .destructive) { drop = true } }
                Button(s.myVoice ? "Record Again…" : "Add My Voice…") { adding = true }
            }
            .disabled(!free)
        } label: {
            Text("Your own voice")
            Text(!s.listening && s.calls.isEmpty ? "Alapia can speak like you. Callers are always told it's an AI." : "End your conversation first to change this.")
        }
        .sheet(isPresented: $adding) { MyVoiceSheet() }
        .confirmationDialog("Delete the copy of your voice?", isPresented: $drop) {
            Button("Delete", role: .destructive) { engine.send("forget_me") }
        } message: { Text("You can record it again whenever you like.") }
    }
}

struct MyVoiceSheet: View {
    @Environment(Engine.self) private var engine
    @Environment(\.dismiss) private var dismiss
    var body: some View {
        let s = engine.state, r = engine.recording, mode = r?.mode ?? ""
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 6) {
                Text(mode == "done" ? "That's how you sound now" : "Add My Voice").font(.title2.bold())
                Text(mode == "done" ? "Alapia speaks with your voice from now on. You can pick another one in the voice list at any time."
                     : "Sit somewhere quiet and read this aloud, the way you talk on the phone. It takes 25 seconds. Use only your own voice.")
                    .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if mode != "done", s.script.count == 2 {
                VStack(alignment: .leading, spacing: 8) {
                    Text(s.script[0]).fontWeight(.semibold)
                    Text(s.script[1])
                }
                .font(.title3).lineSpacing(4).fixedSize(horizontal: false, vertical: true)
                .padding(16).frame(maxWidth: .infinity, alignment: .leading)
                .background(.quaternary.opacity(0.5), in: .rect(cornerRadius: 12))
            }
            if !s.error.isEmpty { Label(s.error, systemImage: "exclamationmark.triangle.fill").foregroundStyle(.orange).fixedSize(horizontal: false, vertical: true) }
            if engine.micDenied { Text("Alapia may not use the microphone. Allow it in System Settings, Privacy & Security, Microphone.").foregroundStyle(.orange) }
            progress(mode, r)
            HStack {
                if mode != "done" {
                    Text("The recording is not kept, only what makes your voice yours. It stays on this Mac.").font(.callout).foregroundStyle(.secondary)
                        .fixedSize(horizontal: false, vertical: true)
                }
                Spacer(minLength: 12)
                buttons(mode)
            }
        }
        .padding(24).frame(width: 520)
        .tint(.other)
        .interactiveDismissDisabled(s.busy)
        .onAppear { engine.recording = nil; engine.state.error = "" }
    }

    @ViewBuilder private func progress(_ mode: String, _ r: Recording?) -> some View {
        if let job = engine.state.jobs["speech"] {
            ProgressView(value: job.part) { Text("Downloading · \(size(job.done)) of \(size(job.total))").monospacedDigit() }
        } else if let r, mode == "wait" {
            Text("Starting in \(r.left)…").font(.headline).monospacedDigit()
        } else if let r, mode == "record" {
            HStack(spacing: 12) {
                Image(systemName: "mic.fill").foregroundStyle(.red)
                Gauge(value: min(1, r.level * 1.5)) { EmptyView() }.gaugeStyle(.accessoryLinearCapacity).animation(.linear(duration: 0.1), value: r.level)
                    .accessibilityLabel("Loudness")
                Text("\(r.left) s left").monospacedDigit().foregroundStyle(.secondary).frame(width: 70, alignment: .trailing)
            }
        } else if mode == "copy" {
            HStack { ProgressView().controlSize(.small); Text("Copying your voice…") }
        }
    }

    @ViewBuilder private func buttons(_ mode: String) -> some View {
        let s = engine.state
        if mode == "done" {
            Button("Play Again") { engine.send("preview") }
            Button("Done") { dismiss() }.keyboardShortcut(.defaultAction)
        } else {
            Button("Cancel") { engine.send("cancel"); dismiss() }.keyboardShortcut(.cancelAction).disabled(mode == "copy")
            if s.addonBytes > 0 {
                Button("Download \(size(s.addonBytes))") { engine.send("addon") }.keyboardShortcut(.defaultAction).disabled(s.busy)
                    .help("Speaking like you needs a more expressive voice engine. You only download it once.")
            } else {
                Button("Record") { engine.record() }.keyboardShortcut(.defaultAction).disabled(s.busy || s.listening || !s.calls.isEmpty)
            }
        }
    }
}
