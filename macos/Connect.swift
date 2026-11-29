import Foundation
import AppKit
import SwiftUI
import UniformTypeIdentifiers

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

struct ProbeResult: Codable {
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
        case "pass": return Palette.accent
        case "limited": return Color(red: 0.52, green: 0.30, blue: 0.08)
        case "fail", "blocked": return Color(red: 0.64, green: 0.16, blue: 0.21)
        default: return .secondary
        }
    }
}

struct ExitInfo: Codable {
    let state: String
    let ip: String?
    let country: String?
    let city: String?
    let asn: String?
    let signals: [String]?
    let assessment: String?
    let checkedFlags: Int?
    let riskScore: Int?

    enum CodingKeys: String, CodingKey {
        case state, ip, country, city, asn, signals, assessment, source, detail
        case checkedFlags = "checked_flags"
        case riskScore = "risk_score"
    }
    let source: String?
    let detail: String?
}

struct Event: Decodable {
    let event: String
    let services: [Service]?
    let message: String?
    let count: Int?
    let total: Int?
    let phase: String?
}

struct StartEvent: Decodable {
    let checks: [String]
    let demo: Bool?
}

struct Node: Identifiable, Codable {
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
        let home = FileManager.default.homeDirectoryForCurrentUser.path
        let candidates = [home + "/.local/bin/python3", "/opt/homebrew/bin/python3",
                          "/usr/local/bin/python3", "/usr/bin/python3"]
        guard let python = candidates.first(where: FileManager.default.isExecutableFile(atPath:)) else {
            throw NSError(domain: "Connect", code: 3, userInfo: [NSLocalizedDescriptionKey: "请先安装 Python 3.9 或更新版本。"])
        }
        p.executableURL = URL(fileURLWithPath: python)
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
    @Published var scanServices: [Service] = []
    @Published var profile: URL?
    @Published var core: URL?
    @Published private(set) var customChecks: [CustomCheck] = []
    @Published var model = ""
    @Published var node = ""
    @Published var ip = false
    @Published var successesOnly = false
    @Published var search = ""
    @Published var isDemo = false
    @Published var cancelled = false
    @Published var status = "就绪"
    @Published var progress: Double = 0
    @Published var scanning = false
    @Published var error: String?
    private var process: Process?
    private var buffer = Data()
    private var output: Pipe?
    private var finished = false
    @Published var tested: [String] = []

    private static let defaultCatalogURL = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        .appendingPathComponent("AI Connectivity Lab", isDirectory: true)
        .appendingPathComponent("checks.json")

    private let catalogURL: URL

    init(catalogURL: URL? = nil) {
        self.catalogURL = catalogURL ?? Self.defaultCatalogURL
        do {
            services = try Backend.list(nil)
            selectDefaults()
            if FileManager.default.fileExists(atPath: self.catalogURL.path) {
                let data = try Data(contentsOf: self.catalogURL)
                let saved = try JSONDecoder().decode([CustomCheck].self, from: data)
                services = try Backend.list(self.catalogURL)
                customChecks = saved
            }
        } catch { self.error = error.localizedDescription }
    }

    func saveCustomChecks(_ checks: [CustomCheck], enabling id: String? = nil) throws {
        let data = try JSONEncoder().encode(checks)
        let staging = FileManager.default.temporaryDirectory
            .appendingPathComponent(UUID().uuidString).appendingPathExtension("json")
        defer { try? FileManager.default.removeItem(at: staging) }
        try data.write(to: staging, options: .atomic)
        let validatedServices = try Backend.list(staging)
        try FileManager.default.createDirectory(at: self.catalogURL.deletingLastPathComponent(),
                                                withIntermediateDirectories: true)
        try data.write(to: self.catalogURL, options: .atomic)
        services = validatedServices
        customChecks = checks
        selected.formIntersection(services.map(\.id))
        if let id { selected.insert(id) }
    }

    var matches: Int { rows.values.filter { $0.passed == tested.count && !tested.isEmpty }.count }

    var cliChecks: Set<String> { Set(scanServices.filter { $0.kind == "cli" }.map(\.id)) }

    var ranked: [Node] {
        let cli = cliChecks
        return rows.values.sorted { a, b in
            if a.passed != b.passed { return a.passed > b.passed }
            let aTime = a.webMilliseconds(excluding: cli) ?? Int.max
            let bTime = b.webMilliseconds(excluding: cli) ?? Int.max
            if aTime != bTime { return aTime < bTime }
            return a.name.localizedStandardCompare(b.name) == .orderedAscending
        }
    }

    var visibleRows: [Node] {
        ranked.filter { row in
            (!successesOnly || row.passed == tested.count) &&
            (search.isEmpty || row.name.localizedCaseInsensitiveContains(search))
        }
    }

    var activeNode: Node? {
        visibleRows.first(where: { $0.id == selection }) ?? visibleRows.first
    }

    var bestLatency: Int? {
        let cli = cliChecks
        return rows.values.compactMap { $0.webMilliseconds(excluding: cli) }.min()
    }

    func selectDefaults() {
        selected = Set(services.filter(\.enabledByDefault).map(\.id))
    }

    func exportReport() {
        let panel = NSSavePanel()
        panel.allowedContentTypes = [.json]
        panel.nameFieldStringValue = "connectivity-report.json"
        guard panel.runModal() == .OK, let url = panel.url else { return }
        do {
            let report = Report(checks: tested, nodes: ranked, cancelled: cancelled, demo: isDemo)
            let encoder = JSONEncoder()
            encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
            try encoder.encode(report).write(to: url, options: .atomic)
        } catch { self.error = error.localizedDescription }
    }

    private struct Report: Encodable {
        let checks: [String]
        let nodes: [Node]
        let cancelled: Bool
        let demo: Bool
    }

    func start(demo: Bool = false) {
        guard !scanning, demo || !selected.isEmpty else { return }
        let checks = services.filter { selected.contains($0.id) }.map(\.id)
        var args = checks.flatMap { ["--check", $0] }
        if demo { args = ["--demo"] }
        if let profile { args += ["--profile", profile.path] }
        if let core { args += ["--core", core.path] }
        if !demo && !customChecks.isEmpty { args += ["--catalog-file", self.catalogURL.path] }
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
            isDemo = demo
            cancelled = false
            scanServices = services
            tested = demo ? [] : checks
            search = ""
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
                    self.cancelled = !self.finished && code == 130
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
            case "start":
                if let start = try? JSONDecoder().decode(StartEvent.self, from: line) {
                    tested = start.checks
                    isDemo = start.demo == true
                }
                status = "正在检测 \(event.total ?? 0) 条线路"
            case "progress":
                let total = max(1, event.total ?? 1)
                let count = event.count ?? 0
                let web = event.phase == "web"
                status = (web ? "网页和接口" : "CLI 与出口") + "  \(count) / \(total)"
                progress = (web ? 0.65 : 0.35) * Double(count) / Double(total) + (web ? 0 : 0.65)
            case "node":
                if let row = try? JSONDecoder().decode(Node.self, from: line) {
                    rows[row.id] = row
                }
            case "done":
                progress = 1
                finished = true
                status = isDemo ? "示例已加载" : "检测完成"
            case "error":
                error = event.message
                status = "检测未完成"
            default: break
            }
        }
    }
}

private enum Palette {
    static let paper = Color(red: 0.94, green: 0.96, blue: 0.97)
    static let ink = Color(red: 0.08, green: 0.15, blue: 0.20)
    static let muted = Color(red: 0.32, green: 0.39, blue: 0.44)
    static let line = Color(red: 0.88, green: 0.91, blue: 0.93)
    static let rail = Color(red: 0.08, green: 0.14, blue: 0.19)
    static let railMuted = Color(red: 0.65, green: 0.73, blue: 0.79)
    static let accent = Color(red: 0.01, green: 0.39, blue: 0.34)
    static let mint = Color(red: 0.38, green: 0.88, blue: 0.73)
    static let selected = Color(red: 0.88, green: 0.96, blue: 0.94)
}

private struct Surface: ViewModifier {
    func body(content: Content) -> some View {
        content
            .background(.white, in: RoundedRectangle(cornerRadius: 14))
            .overlay(RoundedRectangle(cornerRadius: 14).strokeBorder(Palette.line))
    }
}

struct ContentView: View {
    @StateObject private var store = ScanStore()
    @State private var advanced = false
    @State private var webExpanded = false
    @State private var cliExpanded = false
    @State private var customExpanded = false
    @State private var editingCatalog = false
    private let openDemo = CommandLine.arguments.contains("--demo")

    var body: some View {
        HStack(spacing: 0) {
            sidebar.frame(width: 246)
            workspace
        }
        .frame(minWidth: 1100, minHeight: 720)
        .background(Palette.paper)
        .foregroundStyle(Palette.ink)
        .preferredColorScheme(.light)
        .onAppear {
            if openDemo && store.rows.isEmpty { store.start(demo: true) }
        }
        .sheet(isPresented: $editingCatalog) {
            CustomCatalogEditor(store: store)
        }
        .alert("检测提示", isPresented: Binding(
            get: { store.error != nil },
            set: { if !$0 { store.error = nil } }
        )) {
            Button("好") { store.error = nil }
        } message: {
            Text(store.error ?? "")
        }
    }

    private var sidebar: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack(spacing: 11) {
                Image(systemName: "point.3.connected.trianglepath.dotted")
                    .font(.system(size: 21, weight: .medium))
                    .foregroundStyle(Palette.rail)
                    .frame(width: 39, height: 39)
                    .background(Palette.mint, in: RoundedRectangle(cornerRadius: 10))
                Text("AI Connectivity Lab")
                    .font(.system(size: 15, weight: .semibold))
                    .foregroundStyle(.white)
                    .fixedSize()
            }
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    configuration
                    Divider().overlay(.white.opacity(0.10))
                    checkSelection
                    Toggle("查询出口与风险标记", isOn: $store.ip)
                        .toggleStyle(.switch)
                        .controlSize(.small)
                        .help("仅查询候选线路，显示脱敏地址。")
                }
                .padding(.vertical, 2)
                .disabled(store.scanning)
            }
            Button {
                store.start(demo: true)
            } label: {
                Label("打开离线示例", systemImage: "sparkle.magnifyingglass")
                    .font(.callout.weight(.medium))
                    .foregroundStyle(Palette.mint)
            }
            .buttonStyle(.plain)
            .disabled(store.scanning)
        }
        .padding(19)
        .foregroundStyle(.white)
        .background(Palette.rail)
        .tint(Palette.mint)
        .environment(\.colorScheme, .dark)
    }

    private var configuration: some View {
        VStack(alignment: .leading, spacing: 9) {
            Label("Mihomo 配置", systemImage: "slider.horizontal.3")
                .font(.caption.weight(.semibold))
                .foregroundStyle(Palette.railMuted)
            fileButton(store.profile?.lastPathComponent ?? "自动读取配置") { store.profile = $0 }
            DisclosureGroup("高级设置", isExpanded: $advanced) {
                VStack(alignment: .leading, spacing: 7) {
                    fileButton(store.core?.lastPathComponent ?? "选择 Mihomo 内核") { store.core = $0 }
                    if store.profile != nil || store.core != nil {
                        Button("恢复自动配置") {
                            store.profile = nil
                            store.core = nil
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(Palette.mint)
                    }
                    TextField("仅测指定线路", text: $store.node)
                    TextField("agy 模型 ID", text: $store.model)
                }
                .padding(.top, 8)
            }
            .font(.caption)
            .foregroundStyle(Palette.railMuted)
        }
    }

    private func fileButton(_ title: String, action: @escaping (URL) -> Void) -> some View {
        Button {
            Self.pickFile(action)
        } label: {
            HStack {
                Text(title).lineLimit(1)
                Spacer()
                Image(systemName: "folder")
            }
            .font(.callout)
            .padding(8)
            .background(.white.opacity(0.09), in: RoundedRectangle(cornerRadius: 7))
        }
        .buttonStyle(.plain)
    }

    private static func pickFile(_ action: (URL) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = false
        panel.allowsMultipleSelection = false
        if panel.runModal() == .OK, let url = panel.url { action(url) }
    }

    private var checkSelection: some View {
        let customIDs = Set(store.customChecks.map(\.id))
        let standard = store.services.filter { !customIDs.contains($0.id) }
        return VStack(alignment: .leading, spacing: 10) {
            HStack {
                Text("检测项").font(.caption.weight(.semibold)).foregroundStyle(Palette.railMuted)
                Spacer()
                Button("Claude 专项") {
                    store.selected = ["claude-web", "anthropic-api"]
                }
                .buttonStyle(.plain).font(.caption).foregroundStyle(Palette.mint)
                .help("选中 Claude 网页和 Anthropic API，可另选 Claude Code CLI。")
                Button("默认") { store.selectDefaults() }
                    .buttonStyle(.plain).font(.caption).foregroundStyle(Palette.railMuted)
            }
            checkGroup("网页和 API", icon: "globe", services: standard.filter { $0.kind != "cli" },
                       expanded: $webExpanded)
            checkGroup("CLI", icon: "terminal", services: standard.filter { $0.kind == "cli" },
                       expanded: $cliExpanded)
            if !customIDs.isEmpty {
                checkGroup("自定义", icon: "slider.horizontal.3",
                           services: store.services.filter { customIDs.contains($0.id) },
                           expanded: $customExpanded)
            }
            Button {
                editingCatalog = true
            } label: {
                Label("管理自定义检测", systemImage: "plus.circle")
                    .font(.caption.weight(.medium))
                    .foregroundStyle(Palette.mint)
            }
            .buttonStyle(.plain)
            .padding(.top, 3)
        }
    }

    private func checkGroup(_ title: String, icon: String, services: [Service],
                            expanded: Binding<Bool>) -> some View {
        let count = services.filter { store.selected.contains($0.id) }.count
        return DisclosureGroup(isExpanded: expanded) {
            VStack(alignment: .leading, spacing: 6) {
                ForEach(services) { service in
                    Toggle(service.label, isOn: Binding(get: {
                        store.selected.contains(service.id)
                    }, set: { enabled in
                        if enabled { store.selected.insert(service.id) }
                        else { store.selected.remove(service.id) }
                    }))
                    .font(.callout)
                    .help(service.kind == "cli" ? "使用本机已登录的账号发送短测试，可能计入用量。" : "")
                }
            }.padding(.top, 8)
        } label: {
            HStack(spacing: 7) {
                Label(title, systemImage: icon).font(.callout.weight(.medium))
                Spacer(minLength: 2)
                Text("\(count)/\(services.count)")
                    .font(.caption.monospacedDigit())
                    .foregroundStyle(Palette.railMuted)
            }
        }
        .padding(8)
        .background(.white.opacity(0.07), in: RoundedRectangle(cornerRadius: 7))
    }

    private var workspace: some View {
        VStack(alignment: .leading, spacing: 18) {
            header
            if store.rows.isEmpty {
                emptyState
            } else {
                metrics
                HStack(alignment: .top, spacing: 14) {
                    results
                    inspector.frame(width: 314)
                }
            }
            footer
        }
        .padding(24)
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
    }

    private var header: some View {
        HStack(alignment: .center, spacing: 10) {
            VStack(alignment: .leading, spacing: 5) {
                HStack(spacing: 9) {
                    Text("线路检测")
                        .font(.system(size: 30, weight: .semibold))
                    if store.isDemo { badge("示例数据", color: Palette.accent) }
                }
                Text(store.isDemo ? "离线示例 · 左侧设置用于下一次检测" : "比较网页、API 与 CLI 的连接结果")
                    .font(.callout)
                    .foregroundStyle(Palette.muted)
            }
            Spacer(minLength: 10)
            if !store.rows.isEmpty {
                Button {
                    store.exportReport()
                } label: {
                    Label("导出 JSON", systemImage: "square.and.arrow.up")
                }
                .controlSize(.large)
                .disabled(store.scanning)
                .help("报告包含线路名称，分享前请检查。")
            }
            if store.scanning {
                Button("取消检测") { store.cancel() }.controlSize(.large)
            } else {
                Button {
                    store.start()
                } label: {
                    Label("开始检测", systemImage: "play.fill")
                }
                .controlSize(.large)
                .buttonStyle(.borderedProminent)
                .tint(Palette.accent)
                .disabled(store.selected.isEmpty)
            }
        }
    }

    private var emptyState: some View {
        VStack(spacing: 14) {
            Image(systemName: "point.3.connected.trianglepath.dotted")
                .font(.system(size: 40, weight: .light))
                .foregroundStyle(Palette.accent)
                .frame(width: 76, height: 76)
                .background(Palette.selected, in: RoundedRectangle(cornerRadius: 22))
            Text(store.scanning ? "正在检测线路" : "从一次检测开始")
                .font(.title2.weight(.semibold))
            Text(store.scanning ? "有结果后会逐条显示。" : "使用本机配置检测线路，或先用示例查看结果。")
                .font(.callout)
                .foregroundStyle(Palette.muted)
            if !store.scanning {
                HStack {
                    Button("选择配置") { Self.pickFile { store.profile = $0 } }
                    Button("查看离线示例") { store.start(demo: true) }
                }
                .controlSize(.large)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .modifier(Surface())
    }

    private var metrics: some View {
        HStack(spacing: 12) {
            metric("已检测线路", value: "\(store.rows.count)", icon: "point.topleft.down.to.point.bottomright.curvepath")
            metric("全部可达", value: "\(store.matches)", icon: "checkmark.circle")
            metric("最快网页 / API", value: latency(store.bestLatency), icon: "timer")
        }
    }

    private func metric(_ title: String, value: String, icon: String) -> some View {
        HStack(spacing: 11) {
            Image(systemName: icon)
                .font(.system(size: 16, weight: .medium))
                .foregroundStyle(Palette.accent)
                .frame(width: 38, height: 38)
                .background(Palette.selected, in: RoundedRectangle(cornerRadius: 9))
            VStack(alignment: .leading, spacing: 4) {
                Text(title).font(.caption).foregroundStyle(Palette.muted)
                Text(value).font(.system(size: 20, weight: .semibold)).monospacedDigit()
            }
            Spacer(minLength: 0)
        }
        .padding(12)
        .frame(maxWidth: .infinity, alignment: .leading)
        .modifier(Surface())
    }

    private var results: some View {
        let visible = store.visibleRows
        let activeID = store.activeNode?.id
        return VStack(spacing: 0) {
            HStack(spacing: 10) {
                Text("线路").font(.headline)
                Spacer(minLength: 3)
                HStack(spacing: 5) {
                    Image(systemName: "magnifyingglass").foregroundStyle(Palette.muted)
                    TextField("搜索线路", text: $store.search).textFieldStyle(.plain)
                }
                .padding(7)
                .background(Palette.paper, in: RoundedRectangle(cornerRadius: 7))
                .frame(width: 117)
                Toggle("只看可达", isOn: $store.successesOnly)
                    .toggleStyle(.switch)
                    .controlSize(.mini)
                    .font(.caption)
                    .tint(Palette.accent)
            }
            .padding(12)
            Divider()
            routeColumns(name: "名称", score: "可达", time: "耗时", country: "出口")
                .font(.caption.weight(.medium))
                .foregroundStyle(Palette.muted)
                .padding(.vertical, 8)
            Divider()
            if visible.isEmpty {
                Text("没有符合条件的线路")
                    .foregroundStyle(Palette.muted)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            } else {
                ScrollView {
                    LazyVStack(spacing: 4) {
                        ForEach(visible) { row in
                            Button {
                                store.selection = row.id
                            } label: {
                                routeColumns(name: row.name, score: "\(row.passed)/\(store.tested.count)",
                                             time: latency(row.webMilliseconds(excluding: store.cliChecks)),
                                             country: row.geo?.country ?? "—")
                                    .font(.callout)
                                    .padding(.vertical, 9)
                                    .contentShape(Rectangle())
                                    .background(activeID == row.id ? Palette.selected : .clear,
                                                in: RoundedRectangle(cornerRadius: 8))
                            }
                            .buttonStyle(.plain)
                            .accessibilityAddTraits(activeID == row.id ? .isSelected : [])
                        }
                    }
                    .padding(5)
                }
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .modifier(Surface())
    }

    private func routeColumns(name: String, score: String, time: String, country: String) -> some View {
        HStack(spacing: 8) {
            Text(name).lineLimit(1).frame(maxWidth: .infinity, alignment: .leading)
            Text(score).monospacedDigit().frame(width: 52, alignment: .trailing)
            Text(time).monospacedDigit().frame(width: 68, alignment: .trailing)
            Text(country).frame(width: 34, alignment: .trailing)
        }
        .padding(.horizontal, 12)
    }

    private var inspector: some View {
        VStack(alignment: .leading, spacing: 0) {
            Label("检测详情", systemImage: "list.bullet.rectangle")
                .font(.headline)
                .padding(12)
            Divider()
            if let row = store.activeNode {
                ScrollView {
                    VStack(alignment: .leading, spacing: 13) {
                        HStack(alignment: .firstTextBaseline) {
                            Text(row.name).font(.title3.weight(.semibold)).lineLimit(2)
                            Spacer(minLength: 5)
                            badge("\(row.passed)/\(store.tested.count) 可达", color: Palette.accent)
                        }
                        if let geo = row.geo { exitCard(geo) }
                        ForEach(store.scanServices.filter { store.tested.contains($0.id) }) { service in
                            checkRow(service.label, result: row.checks[service.id])
                        }
                    }
                    .padding(12)
                }
            } else {
                Text("选择一条线路查看结果").font(.callout).foregroundStyle(Palette.muted)
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .topLeading)
        .modifier(Surface())
    }

    private func checkRow(_ label: String, result: ProbeResult?) -> some View {
        VStack(alignment: .leading, spacing: 4) {
            HStack {
                Text(label).font(.callout.weight(.medium))
                Spacer()
                badge(result?.title ?? "未测", color: result?.color ?? Palette.muted)
            }
            if let result {
                Text(result.detail)
                    .font(.caption)
                    .foregroundStyle(Palette.muted)
                    .fixedSize(horizontal: false, vertical: true)
            }
        }
    }

    private func exitCard(_ geo: ExitInfo) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            HStack {
                Label("出口", systemImage: "location").font(.caption.weight(.semibold))
                Spacer()
                if let assessment = geo.assessment {
                    let titles = ["flagged": "命中标记", "no_flags": "未命中",
                                  "partial": "资料不全", "unavailable": "未取得"]
                    badge(titles[assessment] ?? assessment, color: assessment == "flagged"
                          ? Color(red: 0.52, green: 0.30, blue: 0.08) : Palette.muted)
                }
            }
            if geo.state == "pass" {
                Text([geo.country, geo.city, geo.asn, geo.ip].compactMap { $0 }.filter { !$0.isEmpty }
                    .joined(separator: " · "))
                    .font(.caption.monospaced())
                    .textSelection(.enabled)
                Text([geo.source, geo.signals?.joined(separator: "、"), geo.checkedFlags.map { "\($0)/4 项" }]
                    .compactMap { $0 }.joined(separator: " · "))
                    .font(.caption)
                    .foregroundStyle(Palette.muted)
                if let score = geo.riskScore {
                    Text("来源风险评分 \(score)/100").font(.caption).foregroundStyle(Palette.muted)
                }
            } else {
                Text(geo.detail ?? "出口未确认").font(.caption).foregroundStyle(Palette.muted)
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(9)
        .background(Palette.paper, in: RoundedRectangle(cornerRadius: 8))
    }

    private func badge(_ title: String, color: Color) -> some View {
        Text(title)
            .font(.caption2.weight(.semibold))
            .foregroundStyle(color)
            .padding(.vertical, 4)
            .padding(.horizontal, 7)
            .background(color.opacity(0.10), in: Capsule())
    }

    private func latency(_ milliseconds: Int?) -> String {
        milliseconds.map { "\($0) ms" } ?? "—"
    }

    private var footer: some View {
        HStack(spacing: 9) {
            Circle().fill(store.scanning ? .orange : Palette.accent).frame(width: 6, height: 6)
            Text(store.status)
            if store.scanning {
                ProgressView(value: store.progress).tint(Palette.accent).frame(maxWidth: 160)
            }
            Spacer()
            if !store.rows.isEmpty {
                Text("显示 \(store.visibleRows.count) / \(store.rows.count) 条线路").monospacedDigit()
            }
        }
        .font(.caption)
        .foregroundStyle(Palette.muted)
    }
}

@main
struct ConnectApp: App {
    @MainActor init() {
        if CommandLine.arguments.contains("--self-test") {
            let ids = (try? Backend.list(nil).map(\.id)) ?? []
            guard ["google", "gemini", "agy", "codex-cli", "claude-cli"].allSatisfy(ids.contains) else { exit(1) }
            let folder = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
            let catalog = folder.appendingPathComponent("checks.json")
            let example = CustomCheck(id: "example-docs", label: "Example", url: "https://example.com/", statuses: [200])
            do {
                let store = ScanStore(catalogURL: catalog)
                try store.saveCustomChecks([example], enabling: example.id)
                let restored = ScanStore(catalogURL: catalog)
                guard store.selected.contains(example.id), restored.customChecks.first?.id == example.id,
                      restored.services.contains(where: { $0.id == example.id }) else { exit(1) }
                try FileManager.default.removeItem(at: folder)
            } catch {
                try? FileManager.default.removeItem(at: folder)
                print(error.localizedDescription)
                exit(1)
            }
            print("App bundle, probe catalog, and custom checks verified")
            exit(0)
        }
    }

    var body: some Scene {
        WindowGroup("AI Connectivity Lab") { ContentView() }
            .defaultSize(width: 1240, height: 764)
    }
}
