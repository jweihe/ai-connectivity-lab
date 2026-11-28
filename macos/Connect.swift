import Foundation
import AppKit
import SwiftUI

struct Service: Decodable, Identifiable {
    let id: String
    let label: String
    let kind: String
    let enabledByDefault: Bool

    enum CodingKeys: String, CodingKey {
        case id, label, kind
        case enabledByDefault = "enabled_by_default"
    }
}

struct ProbeResult: Decodable {
    let state: String
    let detail: String
    let seconds: Double?

    var passed: Bool { state == "pass" || state == "limited" }
    var title: String {
        switch state {
        case "pass": return "通过"
        case "limited": return "可达 · 限流"
        case "blocked": return "受限"
        case "unknown": return "未确认"
        default: return "未通过"
        }
    }
    var color: Color {
        switch state {
        case "pass": return .green
        case "limited": return .orange
        case "fail", "blocked": return .red
        default: return .secondary
        }
    }
}

struct ExitInfo: Decodable {
    let state: String
    let ip: String?
    let country: String?
    let city: String?
    let asn: String?
    let signals: [String]?
    let source: String?
    let detail: String?
}

struct Event: Decodable {
    let event: String
    let services: [Service]?
    let name: String?
    let message: String?
    let count: Int?
    let total: Int?
    let phase: String?
    let checks: [String: ProbeResult]?
    let geo: ExitInfo?
}

struct Node: Identifiable {
    var id: String { name }
    let name: String
    let checks: [String: ProbeResult]
    let geo: ExitInfo?
    var passed: Int { checks.values.filter(\.passed).count }
    func webMilliseconds(excluding cliChecks: Set<String>) -> Int? {
        let times = checks.filter { !cliChecks.contains($0.key) && $0.value.passed }
            .values.compactMap(\.seconds)
        guard !times.isEmpty else { return nil }
        return Int((times.reduce(0, +) / Double(times.count) * 1_000).rounded())
    }
}

enum Backend {
    static func make(_ args: [String]) throws -> Process {
        guard let url = Bundle.main.url(forResource: "probes", withExtension: "py") else {
            throw NSError(domain: "Connect", code: 1, userInfo: [NSLocalizedDescriptionKey: "找不到随 App 安装的检测后端。"])
        }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: "/usr/bin/python3")
        p.arguments = ["-B", "-u", url.path] + args
        var env = ProcessInfo.processInfo.environment
        let paths = FileManager.default.homeDirectoryForCurrentUser.path + "/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin"
        env["PATH"] = paths + ":" + (env["PATH"] ?? "")
        p.environment = env
        p.standardInput = FileHandle.nullDevice
        return p
    }

    static func list(_ path: URL?) throws -> [Service] {
        let p = try make(["--catalog"] + (path.map { ["--catalog-file", $0.path] } ?? []))
        let pipe = Pipe()
        p.standardOutput = pipe
        p.standardError = FileHandle.nullDevice
        try p.run()
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        let response = try JSONDecoder().decode(Event.self, from: data)
        if p.terminationStatus != 0 || response.services == nil {
            throw NSError(domain: "Connect", code: 2, userInfo: [NSLocalizedDescriptionKey: response.message ?? "无法读取检测项。"])
        }
        return response.services ?? []
    }
}

@MainActor
final class ScanStore: ObservableObject {
    @Published var services: [Service] = []
    @Published var selected: Set<String> = []
    @Published var rows: [String: Node] = [:]
    @Published var selection: String?
    @Published var profile: URL?
    @Published var core: URL?
    @Published var custom: URL?
    @Published var model = ""
    @Published var node = ""
    @Published var ip = false
    @Published var successesOnly = false
    @Published var status = "就绪"
    @Published var progress: Double = 0
    @Published var scanning = false
    @Published var error: String?
    private var process: Process?
    private var buffer = Data()
    private var output: Pipe?
    private var finished = false
    var tested: [String] = []

    init() { loadCatalog(nil, useDefaults: true) }

    func loadCatalog(_ path: URL?, useDefaults: Bool = false) {
        do {
            let data = try Backend.list(path)
            services = data
            if useDefaults {
                selected = Set(data.filter(\.enabledByDefault).map(\.id))
            } else {
                selected.formIntersection(data.map(\.id))
            }
            custom = path
            error = nil
        } catch { self.error = error.localizedDescription }
    }

    var matches: Int { rows.values.filter { $0.passed == tested.count && !tested.isEmpty }.count }

    var cliChecks: Set<String> { Set(services.filter { $0.kind == "cli" }.map(\.id)) }

    var orderedRows: [Node] {
        let cli = cliChecks
        return rows.values.filter { !successesOnly || $0.passed == tested.count }.sorted { a, b in
            if a.passed != b.passed { return a.passed > b.passed }
            let aTime = a.webMilliseconds(excluding: cli) ?? Int.max
            let bTime = b.webMilliseconds(excluding: cli) ?? Int.max
            if aTime != bTime { return aTime < bTime }
            return a.name.localizedStandardCompare(b.name) == .orderedAscending
        }
    }

    func start() {
        guard !scanning, !selected.isEmpty else { return }
        tested = services.filter { selected.contains($0.id) }.map(\.id)
        var args = tested.flatMap { ["--check", $0] }
        if let profile { args += ["--profile", profile.path] }
        if let core { args += ["--core", core.path] }
        if let custom { args += ["--catalog-file", custom.path] }
        if !model.isEmpty { args += ["--model", model] }
        if !node.isEmpty { args += ["--node", node] }
        if ip { args += ["--ip"] }
        do {
            let p = try Backend.make(args)
            let pipe = Pipe()
            self.process = p
            self.output = pipe
            buffer.removeAll(keepingCapacity: true)
            finished = false
            rows = [:]
            selection = nil
            successesOnly = false
            error = nil
            progress = 0
            status = "正在准备代理"
            scanning = true
            p.standardOutput = pipe
            p.standardError = FileHandle.nullDevice
            pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
                let bytes = handle.availableData
                if bytes.isEmpty { handle.readabilityHandler = nil }
                DispatchQueue.main.async { self?.append(bytes) }
            }
            p.terminationHandler = { [weak self] child in
                let code = child.terminationStatus
                DispatchQueue.main.asyncAfter(deadline: .now() + .milliseconds(100)) {
                    guard let self else { return }
                    self.scanning = false
                    self.process = nil
                    self.output = nil
                    if !self.finished && self.error == nil {
                        self.status = code == 130 ? "已取消" : "检测已结束"
                        if code != 0 && code != 130 { self.error = "检测后端退出。请检查本机 Python 和配置。" }
                    }
                }
            }
            try p.run()
        } catch {
            self.error = error.localizedDescription
            scanning = false
            process = nil
            output = nil
        }
    }

    func cancel() {
        guard let process, process.isRunning else { return }
        status = "正在取消，等待当前请求结束"
        process.terminate()
    }

    private func append(_ data: Data) {
        buffer.append(data)
        while let newline = buffer.firstIndex(of: 10) {
            let line = Data(buffer[..<newline])
            buffer.removeSubrange(...newline)
            guard let event = try? JSONDecoder().decode(Event.self, from: line) else { continue }
            switch event.event {
            case "start": status = "正在检测 \(event.total ?? 0) 个节点"
            case "progress":
                let total = max(1, event.total ?? 1)
                let count = event.count ?? 0
                let web = event.phase == "web"
                status = (web ? "网页和接口" : "CLI 与出口") + "  \(count) / \(total)"
                progress = (web ? 0.65 : 0.35) * Double(count) / Double(total) + (web ? 0 : 0.65)
            case "node":
                if let name = event.name {
                    rows[name] = Node(name: name, checks: event.checks ?? [:], geo: event.geo)
                    if selection == nil { selection = orderedRows.first?.name }
                }
            case "done":
                progress = 1
                finished = true
                status = "检测完成"
                selection = orderedRows.first?.name
            case "error":
                error = event.message
                status = "检测未完成"
            default: break
            }
        }
    }
}

struct ContentView: View {
    @StateObject private var store = ScanStore()
    @State private var advanced = false

    var body: some View {
        HSplitView {
            controls.frame(minWidth: 245, idealWidth: 270, maxWidth: 300)
            VStack(alignment: .leading, spacing: 0) {
                headline
                Divider()
                if store.rows.isEmpty {
                    VStack(spacing: 11) {
                        Image(systemName: "point.3.connected.trianglepath.dotted").font(.system(size: 36)).foregroundStyle(Color.accentColor)
                        Text("还没有检测结果").font(.title3.weight(.semibold))
                        Text("选择要检查的服务，然后开始扫描。").foregroundStyle(.secondary)
                    }
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
                } else {
                    Table(store.orderedRows, selection: $store.selection) {
                        TableColumn("节点") { row in Text(row.name).lineLimit(1) }.width(min: 135, ideal: 185)
                        TableColumn("通过") { row in Text("\(row.passed) / \(store.tested.count)").monospacedDigit() }.width(60)
                        TableColumn("网页 / API 耗时") { row in
                            Text(row.webMilliseconds(excluding: store.cliChecks).map { "\($0) ms" } ?? "—")
                                .monospacedDigit()
                        }.width(110)
                        TableColumn("出口") { row in Text(row.geo?.country ?? "—") }.width(48)
                    }
                    .frame(minHeight: 190)
                    if let id = store.selection, let row = store.rows[id] {
                        Divider()
                        details(row).frame(minHeight: 150, idealHeight: 210, maxHeight: 280)
                    }
                }
                Divider()
                HStack(spacing: 12) {
                    Text(store.status).foregroundStyle(.secondary)
                    if store.scanning { ProgressView(value: store.progress).frame(maxWidth: 180) }
                    Spacer()
                    Text("\(store.rows.count) 个节点").monospacedDigit().foregroundStyle(.secondary)
                }
                .font(.caption).padding(.horizontal, 20).padding(.vertical, 10)
            }
            .frame(minWidth: 520)
        }
        .frame(minWidth: 850, minHeight: 575)
        .alert("检查提示", isPresented: Binding(get: { store.error != nil }, set: { if !$0 { store.error = nil } })) {
            Button("好") { store.error = nil }
        } message: { Text(store.error ?? "") }
    }

    var controls: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 17) {
                Label("AI Connectivity Lab", systemImage: "arrow.triangle.branch")
                    .font(.headline).foregroundStyle(Color.accentColor)
                VStack(alignment: .leading, spacing: 8) {
                    Text("检测项").font(.caption.bold()).foregroundStyle(.secondary)
                    ForEach(store.services) { service in
                        Toggle(service.label, isOn: Binding(get: { store.selected.contains(service.id) }, set: { value in
                            if value { store.selected.insert(service.id) } else { store.selected.remove(service.id) }
                        }))
                        .help(service.kind == "cli" ? "使用本机 CLI 发送短测试提示，可能消耗额度。" : "只测试网页或 HTTP 接口。")
                    }
                }
                Text("CLI 检测会使用本机已登录的账号发送短测试，可能计入用量。")
                    .font(.caption2).foregroundStyle(.secondary)
                Divider()
                VStack(alignment: .leading, spacing: 7) {
                    Toggle("查询出口 IP 与风险标记", isOn: $store.ip)
                    Text("仅候选节点。查询服务会看到代理出口，App 只显示掩码地址。").font(.caption2).foregroundStyle(.secondary)
                }
                DisclosureGroup("配置与扩展", isExpanded: $advanced) {
                    VStack(alignment: .leading, spacing: 8) {
                        picker("节点 YAML", url: store.profile, fallback: "读取 ClashX Meta 当前配置") { store.profile = $0 }
                        picker("Mihomo", url: store.core, fallback: "自动查找本机内核") { store.core = $0 }
                        picker("自定义检测 JSON", url: store.custom, fallback: "只使用内置检测") { store.loadCatalog($0) }
                        TextField("仅测指定节点（可选）", text: $store.node)
                        TextField("agy 模型 ID（可选）", text: $store.model)
                    }
                    .padding(.top, 8)
                }
            }
            .disabled(store.scanning)
            .padding(20)
        }
        .background(Color(nsColor: .underPageBackgroundColor))
    }

    func picker(_ label: String, url: URL?, fallback: String, choose: @escaping (URL?) -> Void) -> some View {
        VStack(alignment: .leading, spacing: 3) {
            HStack {
                Button(label + "…") {
                    let panel = NSOpenPanel()
                    panel.canChooseDirectories = false
                    panel.allowsMultipleSelection = false
                    if panel.runModal() == .OK { choose(panel.url) }
                }
                if url != nil { Button("重置") { choose(nil) }.buttonStyle(.plain).foregroundStyle(.secondary) }
            }
            Text(url?.lastPathComponent ?? fallback).lineLimit(1).font(.caption2).foregroundStyle(.secondary)
        }
    }

    var headline: some View {
        HStack(alignment: .center, spacing: 18) {
            VStack(alignment: .leading, spacing: 5) {
                Text("连接检测").font(.system(size: 30, weight: .semibold, design: .rounded))
                Text(store.rows.isEmpty ? "逐个测试节点，不切换现有代理。" : "\(store.matches) 个节点通过全部所选检测")
                    .font(.subheadline).foregroundStyle(.secondary)
            }
            Spacer()
            Toggle("只显示通过", isOn: $store.successesOnly).toggleStyle(.switch).controlSize(.small).disabled(store.rows.isEmpty)
            if store.scanning {
                Button("取消") { store.cancel() }.controlSize(.large)
            } else {
                Button { store.start() } label: { Label("开始扫描", systemImage: "play.fill") }
                    .buttonStyle(.borderedProminent).controlSize(.large).disabled(store.selected.isEmpty)
            }
        }.padding(20)
    }

    func details(_ row: Node) -> some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 9) {
                Text(row.name).font(.headline)
                if let geo = row.geo {
                    if geo.state == "pass" {
                        Text([geo.country, geo.city, geo.asn, geo.ip].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: "  ·  "))
                            .font(.callout.monospaced())
                        Text((geo.source ?? "出口查询") + " · " + (geo.signals ?? []).joined(separator: "、"))
                            .font(.caption).foregroundStyle(.secondary)
                    } else { Text(geo.detail ?? "出口未确认").font(.caption).foregroundStyle(.secondary) }
                }
                ForEach(store.services.filter { store.tested.contains($0.id) }) { service in
                    HStack(alignment: .firstTextBaseline, spacing: 10) {
                        Text(service.label).frame(width: 138, alignment: .leading)
                        if let check = row.checks[service.id] {
                            Text(check.title).font(.caption.bold()).foregroundStyle(check.color)
                            Text(check.detail).foregroundStyle(.secondary)
                        } else { Text("未测").foregroundStyle(.secondary) }
                    }.font(.callout)
                }
            }.frame(maxWidth: .infinity, alignment: .leading).padding(15)
        }
    }
}

@main
struct ConnectApp: App {
    init() {
        if CommandLine.arguments.contains("--self-test") {
            let ids = (try? Backend.list(nil).map(\.id)) ?? []
            let expected = ["google", "gemini", "agy", "codex-cli", "claude-cli"]
            guard expected.allSatisfy(ids.contains) else { exit(1) }
            print("App bundle and probe catalog verified")
            exit(0)
        }
    }

    var body: some Scene {
        WindowGroup("AI Connectivity Lab") { ContentView() }
            .defaultSize(width: 1020, height: 680)
    }
}
