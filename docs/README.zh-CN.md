# AI Connectivity Lab

[English](../README.md) · [macOS 下载](../../../releases/latest)

**用真实的服务请求，判断哪条线路适合你常用的 AI 工具。** AI Connectivity Lab 逐条测试 Clash/Mihomo 代理，从公开网页和 API 一直查到已登录的 CLI。在一次扫描里就能看到哪些线路覆盖了所选服务、请求耗时，以及失败发生在哪一步。

![新版 macOS 工作台，左侧为检测分组，中间为线路列表，右侧是节点详情](images/route-workspace.jpg)

*离线示例，使用示例线路和结果。*

## 检测范围

| 层级 | 内置检测 | 结果含义 |
| --- | --- | --- |
| 网页 | Google 搜索、Gemini、Codex、Claude | 指定网页或必要资源能否访问 |
| HTTP API | OpenAI、Anthropic | 接口是否响应。预期的 HTTP 401 表示接口可达，需要认证 |
| CLI | Antigravity CLI（`agy`）、Codex CLI、Claude Code | CLI 是否经该节点收到了真实模型回复、在已核实的连接上收到配额或限流响应，或者返回了错误 |
| 代理出口 | 国家、城市、ASN、VPN、代理、机房及 Tor 信号 | 查询服务报告的出口及可用网络标记 |

候选节点按通过项数和请求耗时排序。CLI 与出口查询按需开启，只复测有限数量的候选，跳过的项目显示为「未测」。已核实的配额或限流响应计为可达。单凭 HTTP 拒绝无法确定原因或账号资格。桌面 App 的登录和对话请在对应 App 中验证。

### 出口风险信号与 Claude 专项

打开出口查询后，工具会显示 IPQuery 已命中的 VPN、代理、Tor 和机房标记，以及资料覆盖情况和来源评分。资料缺失时会单独提示。评分用于辅助排查，账号状态以服务商反馈为准。[IPQuery 字段说明](https://ipquery.io/developers/fields)

点左侧「Claude 专项」，或运行 `ai-connectivity scan --preset claude --ip`，可测试 Claude 网页和 Anthropic API，并按需查询出口。可另选 Claude Code，或传入 `--check claude-cli`，检测本机已登录的客户端。认证失败、访问受限和限流会分别显示。[Anthropic 错误码说明](https://platform.claude.com/docs/en/api/errors)

## macOS 快速开始

1. 在 [GitHub Releases](../../../releases/latest) 下载并打开 `.dmg`，把 **AI Connectivity Lab** 拖入「应用程序」。发布包面向 Apple 芯片和 macOS 13 或更新版本，使用临时签名。如果 macOS 拦截首次打开，请按下方步骤操作。
2. 打开 App 可先点「打开离线示例」，也可以直接勾选检测项。默认只勾选公开网页和 API。选中 CLI 检测后，工具会用本机已登录的客户端发送短提示词，可能计入用量。
3. ClashX Meta 用户可读取当前配置和已安装内核。其他客户端可在 **配置与扩展** 里手动选择含内联 `proxies` 的 YAML 和可执行的 Mihomo 内核。如果配置只通过 `proxy-providers` 加载节点，请先准备含实际节点定义的本地 YAML。
4. 开始检测后，可搜索和筛选线路，在右侧查看详情，并按需导出 JSON。需要出口归属或风险信号时，再开启出口查询。

App 内置检测代码。真实检测依赖本机的 Python 3.9+、curl 和 Mihomo 内核。YAML 配置通过 Ruby 读取，JSON 配置可直接使用。启用 CLI 项目前请先安装并登录对应的客户端。


### 如果 macOS 提示 Apple 无法验证 App

从本项目的 GitHub Releases 下载后，先把 App 拖进「应用程序」。

1. 从「应用程序」打开 **AI Connectivity Lab**。看到提示时，点「完成」。
2. 打开 **系统设置 → 隐私与安全性**，向下滚动，在 AI Connectivity Lab 的提示旁点 **「仍要打开」**。
3. 在弹窗中确认「打开」。如果没看到「仍要打开」，回到「应用程序」再尝试打开一次，再返回设置页面。

macOS 会为这个 App 保存放行例外。[Apple 官方说明](https://support.apple.com/zh-cn/102445)

## CLI 与 Python

在源码目录用 Python 3.9 或更新版本安装命令和 Python 包。

```sh
python3 -m pip install .
ai-connectivity demo
ai-connectivity doctor --profile /path/to/config.yaml --core /path/to/mihomo
ai-connectivity checks
ai-connectivity scan --profile /path/to/config.yaml --core /path/to/mihomo
ai-connectivity scan --check gemini --check agy --ip --format csv -o report.csv
```

`demo` 使用离线示例。`doctor` 检查本地依赖和配置，无需访问 AI 服务。用 `--group` 指定策略组，重复传入 `--node` 或 `--check` 选择线路或服务，用 `--limit` 控制 CLI 和出口复测候选数。`--format json` 导出完整报告，`--format jsonl` 流式输出事件。

```python
from ai_connectivity_lab import demo_report, run_scan

print(demo_report().to_json())

report = run_scan(
    profile="/path/to/config.yaml",
    core="/path/to/mihomo",
    checks=["gemini", "openai-api"],
)
for route in report.nodes:
    print(route["name"], route["checks"])
```

`on_event` 接收进度事件，`cancel` 接收 `threading.Event`，用于取消并读取已完成的结果。`ScanReport` 也支持 `as_dict()` 和 `to_csv()`。macOS 导出使用相同的 JSON 结构。

在 App 左侧的「管理自定义检测」里可以添加、编辑或删除 HTTPS 检测。检测项保存在本机，也可导入或导出 JSON，与 CLI 和 Python 入口共用。例如 CLI 用 `--catalog-file examples/checks.json` 加载目录。[示例目录](../examples/checks.json) 包含 HTTPS URL、唯一 ID、名称和允许的状态码，URL 不含账号信息、查询参数或片段。仍可通过 `probes.py` 使用旧的 JSON Lines 入口，或双击 `Scan Nodes.command` 启动原有扫描。

## 隐私与流量范围

- 扫描过程在回环地址上启动临时 Mihomo 实例。系统代理、TUN、当前节点和源配置保持原样。正常退出或取消时会清理临时节点配置。
- 实际访问的服务会看到代理出口 IP。开启出口查询后，会经该节点访问 [IPQuery](https://ipquery.io/developers)。IPQuery 不通时，Cloudflare Trace 可提供脱敏地址和国家，风险标记会显示为未取得。这些标记来自查询服务，无法证明所谓的 IP「纯净度」、住宅归属或平台账号资格。[IPQuery 数据口径](https://ipquery.io/sources)
- 本地结果和命令行 JSON 可能显示节点名称，分享前请检查。仓库中的目录示例和代理模板都使用通用值。

### 可选的按 App 代理

如需将部分桌面应用转发给本机 SOCKS5，可使用 [ProxyBridge](https://proxybridge.interceptsuite.com/docs/installation-macos/)。[配置示例](../profiles/gemini-antigravity.pbprofile) 仅匹配 Gemini、Antigravity 桌面端及模板列出的后台进程，将 TCP 443 转给 `127.0.0.1:7890`，同时关闭 DNS 接管。根据本机设置调整端口和安装路径，在 ProxyBridge 的 **Connections** 核实规则是否命中。扫描功能无需导入这个模板。

## 构建与验证

```sh
python3 -m unittest -v
./macos/build.sh
```

构建脚本为当前机器架构生成 `build/AI Connectivity Lab.app`，执行本地签名并自检内置检测目录。默认 macOS SDK 与 Swift 工具链不匹配时，可通过 `SDKROOT` 指定 SDK。

构建完成后可执行 `./macos/package.sh`，在构建目录生成 `.dmg`。
