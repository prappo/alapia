import PDFKit
import SwiftUI
import UniformTypeIdentifiers

/// One thing the owner has told the AI. Private unless `callers`.
struct Fact: Codable, Identifiable, Hashable { var id = "", title = "", text = "", callers = false }

/// Notes and documents the AI knows, and who may hear them.
struct KnowledgeTab: View {
    @Environment(Engine.self) private var engine
    @State private var editing: Fact?
    @State private var picking = false
    @State private var problem = ""
    @State private var dropping = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            VStack(alignment: .leading, spacing: 4) {
                Text("What the AI knows").font(.title3.weight(.semibold))
                Text("Your hours, prices, address, plans: anything it should be able to answer. It stays on this Mac.")
                    .foregroundStyle(.secondary).fixedSize(horizontal: false, vertical: true)
            }
            if engine.knowledge.isEmpty { empty } else { list }
            if !problem.isEmpty { Text(problem).font(.callout).foregroundStyle(Color.you).fixedSize(horizontal: false, vertical: true) }
            HStack {
                Button("Add Note", systemImage: "square.and.pencil") { editing = Fact() }
                Button("Add File…", systemImage: "doc.badge.plus") { picking = true }
                Spacer()
                Text("PDF, Word, text").font(.callout).foregroundStyle(.tertiary)
            }
        }
        .padding(20)
        .overlay { if dropping { RoundedRectangle(cornerRadius: 12).strokeBorder(Color.other, lineWidth: 2).padding(8).allowsHitTesting(false) } }
        .dropDestination(for: URL.self) { urls, _ in add(urls); return true } isTargeted: { dropping = $0 }
        .fileImporter(isPresented: $picking, allowedContentTypes: Self.kinds, allowsMultipleSelection: true) { if case .success(let u) = $0 { add(u) } }
        .sheet(item: $editing) { FactEditor(fact: $0) }
    }

    private var empty: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("For example").foregroundStyle(.secondary)
            ForEach([Fact(title: "My shop", text: "We're open ten to eight and closed on Friday.", callers: true),
                     Fact(title: "About me", text: "I work from home. My daughter's school ends at two.")], id: \.title) { f in
                Button { editing = f } label: {
                    HStack {
                        VStack(alignment: .leading, spacing: 2) { Text(f.title).fontWeight(.medium); Text(f.text).foregroundStyle(.secondary) }
                        Spacer()
                        Image(systemName: "plus").foregroundStyle(Color.other)
                    }
                    .padding(12).background(RoundedRectangle(cornerRadius: 10, style: .continuous).fill(Color.primary.opacity(0.04))).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
            }
        }
        .frame(maxHeight: .infinity, alignment: .top)
    }

    private var list: some View {
        List(engine.knowledge) { f in
            HStack(spacing: 10) {
                Button { editing = f } label: {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(f.title).fontWeight(.medium).lineLimit(1)
                        Text(f.text.prefix(200)).foregroundStyle(.secondary).lineLimit(1)
                    }
                    .frame(maxWidth: .infinity, alignment: .leading).contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                Picker("Who may hear it", selection: Binding(get: { f.callers }, set: { var g = f; g.callers = $0; engine.teach(g) })) {
                    Label("Only me", systemImage: "lock.fill").tag(false)
                    Label("Callers too", systemImage: "phone.fill").tag(true)
                }
                .labelsHidden().fixedSize()
                Button { engine.send("unknow", ["id": f.id]) } label: { Image(systemName: "trash").contentShape(Rectangle()) }
                    .buttonStyle(.plain).foregroundStyle(.secondary).help("Delete").accessibilityLabel("Delete \(f.title)")
            }
            .padding(.vertical, 5)
        }
        .listStyle(.inset).clipShape(RoundedRectangle(cornerRadius: 10, style: .continuous))
    }

    // ---- files
    private static let kinds: [UTType] = [.pdf, .plainText, .rtf, .html, .commaSeparatedText] + ["docx", "doc", "odt", "md"].compactMap { UTType(filenameExtension: $0) }

    private func add(_ urls: [URL]) {
        problem = ""
        for u in urls {
            let ok = u.startAccessingSecurityScopedResource()
            defer { if ok { u.stopAccessingSecurityScopedResource() } }
            let text = Self.read(u).trimmingCharacters(in: .whitespacesAndNewlines), name = u.deletingPathExtension().lastPathComponent
            if text.isEmpty { problem = "No text found in \(u.lastPathComponent). Scanned pages are pictures, which can't be read yet." }
            else {
                engine.teach(Fact(title: name, text: text))       // private until you say otherwise
                if text.count > 400_000 { problem = "\(u.lastPathComponent) is very long. Only the first part was kept." }
            }
        }
    }
    static func read(_ u: URL) -> String {
        switch u.pathExtension.lowercased() {
        case "pdf": return PDFDocument(url: u)?.string ?? ""
        case "txt", "md", "csv", "text", "markdown":
            var e = String.Encoding.utf8
            return (try? String(contentsOf: u, encoding: .utf8)) ?? (try? String(contentsOf: u, usedEncoding: &e)) ?? ""
        case "docx", "doc", "odt", "rtf", "html", "htm": return (try? NSAttributedString(url: u, options: [:], documentAttributes: nil))?.string ?? ""
        default: return ""
        }
    }
}

private struct FactEditor: View {
    @Environment(Engine.self) private var engine
    @Environment(\.dismiss) private var dismiss
    @State var fact: Fact
    var body: some View {
        VStack(alignment: .leading, spacing: 14) {
            TextField("Title", text: $fact.title, prompt: Text("Title, such as My shop")).textFieldStyle(.roundedBorder).font(.title3)
            TextEditor(text: $fact.text).font(.body).scrollContentBackground(.hidden).padding(8)
                .background(RoundedRectangle(cornerRadius: 8, style: .continuous).fill(Color.primary.opacity(0.05)))
                .overlay(alignment: .topLeading) {
                    if fact.text.isEmpty { Text("Write it as you'd tell a new assistant.").foregroundStyle(.tertiary).padding(.horizontal, 13).padding(.vertical, 8).allowsHitTesting(false) }
                }
                .accessibilityLabel("What the AI should know")
            Toggle(isOn: $fact.callers) {
                Text("Callers may hear this")
                Text(fact.callers ? "The AI can tell anyone who calls." : "Only you. The AI doesn't have it while it's on a call.").foregroundStyle(.secondary)
            }
            .toggleStyle(.switch)
            HStack {
                Spacer()
                Button("Cancel", role: .cancel) { dismiss() }.keyboardShortcut(.cancelAction)
                Button("Save") { engine.teach(fact); dismiss() }.keyboardShortcut(.defaultAction)
                    .disabled(fact.text.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
            }
        }
        .padding(20).frame(width: 460, height: 400).tint(.other)
    }
}
