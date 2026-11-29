import AppKit
import SwiftUI
import UniformTypeIdentifiers

struct CustomCheck: Codable, Identifiable {
    let id: String
    let label: String
    let url: String
    let statuses: [Int]?
}

struct CustomCatalogEditor: View {
    @ObservedObject var store: ScanStore
    @Environment(\.dismiss) private var dismiss
    @State private var label = ""
    @State private var url = ""
    @State private var codes = "200"
    @State private var editing: String?
    @State private var validation: String?

    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            VStack(alignment: .leading, spacing: 6) {
                Text("自定义检测").font(.title2.weight(.semibold))
                Text("添加 HTTPS 服务，选择哪些 HTTP 状态码代表可达。")
                    .font(.callout).foregroundStyle(.secondary)
            }

            if !store.customChecks.isEmpty {
                ScrollView {
                    VStack(alignment: .leading, spacing: 10) {
                        ForEach(store.customChecks) { check in
                            HStack(spacing: 9) {
                                VStack(alignment: .leading, spacing: 3) {
                                    Text(check.label).font(.callout.weight(.medium))
                                    Text(check.url).font(.caption).foregroundStyle(.secondary).lineLimit(1)
                                }
                                Spacer()
                                Button("编辑") {
                                    editing = check.id
                                    label = check.label
                                    url = check.url
                                    codes = (check.statuses ?? [200]).map(String.init).joined(separator: ", ")
                                    validation = nil
                                }
                                Button(role: .destructive) {
                                    perform {
                                        try store.saveCustomChecks(store.customChecks.filter { $0.id != check.id })
                                        if editing == check.id { reset() }
                                    }
                                } label: {
                                    Image(systemName: "trash")
                                }
                                .accessibilityLabel("删除 \(check.label)")
                            }
                        }
                    }
                    .padding(1)
                }
                .frame(maxHeight: 136)
                Divider()
            }

            Grid(alignment: .leading, horizontalSpacing: 14, verticalSpacing: 10) {
                GridRow {
                    Text("名称")
                    TextField("服务名称", text: $label)
                }
                GridRow {
                    Text("地址")
                    TextField("https://example.com/health", text: $url)
                }
                GridRow {
                    Text("状态码")
                    TextField("200, 204", text: $codes)
                }
            }
            .textFieldStyle(.roundedBorder)

            if let validation {
                Text(validation).font(.caption).foregroundStyle(.red).textSelection(.enabled)
            }
            HStack {
                Button("导入 JSON…", action: importCatalog)
                Button("导出 JSON…", action: exportCatalog).disabled(store.customChecks.isEmpty)
                Spacer()
                if editing != nil { Button("取消编辑", action: reset) }
                Button(editing == nil ? "添加检测" : "保存检测", action: save)
                    .buttonStyle(.borderedProminent)
                    .disabled(label.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ||
                              url.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                Button("完成") { dismiss() }
            }
        }
        .padding(22)
        .frame(width: 515)
    }

    private func save() {
        let entries = codes.split(separator: ",", omittingEmptySubsequences: false)
        let statuses = entries.compactMap { Int($0.trimmingCharacters(in: .whitespaces)) }
        guard !statuses.isEmpty, statuses.count == entries.count, statuses.allSatisfy({ (200...499).contains($0) }) else {
            validation = "请输入逗号分隔的 HTTP 状态码，例如 200, 204。"
            return
        }
        let id = editing ?? "custom-" + UUID().uuidString.prefix(12).lowercased()
        let check = CustomCheck(id: id, label: label.trimmingCharacters(in: .whitespacesAndNewlines),
                                url: url.trimmingCharacters(in: .whitespacesAndNewlines), statuses: statuses)
        perform {
            var checks = store.customChecks
            if let index = checks.firstIndex(where: { $0.id == id }) { checks[index] = check }
            else { checks.append(check) }
            try store.saveCustomChecks(checks, enabling: editing == nil ? id : nil)
            reset()
        }
    }

    private func reset() {
        label = ""
        url = ""
        codes = "200"
        editing = nil
        validation = nil
    }

    private func perform(_ action: () throws -> Void) {
        do {
            validation = nil
            try action()
        } catch { validation = error.localizedDescription }
    }

    private func importCatalog() {
        let panel = NSOpenPanel()
        panel.allowedContentTypes = [.json]
        if panel.runModal() == .OK, let url = panel.url {
            perform {
                let incoming = try JSONDecoder().decode([CustomCheck].self, from: Data(contentsOf: url))
                try store.saveCustomChecks(store.customChecks + incoming)
                reset()
            }
        }
    }

    private func exportCatalog() {
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.json]
        panel.nameFieldStringValue = "checks.json"
        if panel.runModal() == .OK, let url = panel.url {
            perform {
                let encoder = JSONEncoder()
                encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
                try encoder.encode(store.customChecks).write(to: url, options: .atomic)
            }
        }
    }
}
