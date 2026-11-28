# AI Connectivity Lab

[English](../README.md) · [macOS 下载](../../../releases/latest)

**用真实的服务请求，判断哪条线路适合你常用的 AI 工具。** AI Connectivity Lab 逐条测试 Clash/Mihomo 代理，从公开网页和 API 一直查到已登录的 CLI。在一次扫描里就能看到哪些线路覆盖了所选服务、请求耗时，以及失败发生在哪一步。

![AI Connectivity Lab 对比七条示例线路的网页和 API 检测结果](images/web-api-scan.jpg)

*两张截图均使用示例线路和结果。*

<details>
<summary>查看 CLI 检测结果与脱敏出口信息</summary>

![节点详情中的脱敏出口 IP，以及 CLI 的限流、模型回复和超时结果](images/cli-and-exit-details.png)

</details>

## 检测范围

| 层级 | 内置检测 | 结果含义 |
| --- | --- | --- |
| 网页 | Google 搜索、Gemini、Codex、Claude | 指定网页或必要资源能否访问 |
| HTTP API | OpenAI、Anthropic | 接口是否响应。预期的 HTTP 401 表示接口可达，需要认证 |
| CLI | Antigravity CLI（`agy`）、Codex CLI、Claude Code | CLI 是否经该节点收到了真实模型回复、在已核实的连接上收到配额或限流响应，或者返回了错误 |
| 代理出口 | 国家、城市、ASN、VPN、代理、机房及 Tor 信号 | 查询服务报告的出口及可用网络标记 |

候选节点按通过项数和请求耗时排序。CLI 与出口查询按需开启，只复测有限数量的候选，跳过的项目显示为「未测」。已核实的配额或限流响应计为可达。单凭 HTTP 拒绝无法确定原因或账号资格。桌面 App 的登录和对话请在对应 App 中验证。

## macOS 快速开始

1. 在 [GitHub Releases](../../../releases/latest) 下载并打开 `.dmg`，把 **AI Connectivity Lab** 拖入「应用程序」。发布包面向 Apple 芯片和 macOS 13 或更新版本，使用临时签名。如果 macOS 拦截首次打开，请按下方步骤操作。
2. 在 App 里勾选检测项。默认只勾选公开网页和 API。选中 CLI 检测后，工具会用本机已登录的客户端发送短提示词，可能计入用量。
3. ClashX Meta 用户可读取当前配置和已安装内核。其他客户端可在 **配置与扩展** 里手动选择含内联 `proxies` 的 YAML 和可执行的 Mihomo 内核。如果配置只通过 `proxy-providers` 加载节点，请先准备含实际节点定义的本地 YAML。
4. 开始扫描，点选节点查看详情。需要出口归属和风险信号时，再开启出口查询。

App 内置检测代码，运行依赖本机的 Python 3.9+、Ruby、curl 和 Mihomo 内核。启用 CLI 项目前请先安装并登录对应的客户端。


### 如果 macOS 提示 Apple 无法验证 App

从本项目的 GitHub Releases 下载后，先把 App 拖进「应用程序」。

1. 从「应用程序」打开 **AI Connectivity Lab**。看到提示时，点「完成」。
2. 打开 **系统设置 → 隐私与安全性**，向下滚动，在 AI Connectivity Lab 的提示旁点 **「仍要打开」**。
3. 在弹窗中确认「打开」。如果没看到「仍要打开」，回到「应用程序」再尝试打开一次，再返回设置页面。

macOS 会为这个 App 保存放行例外。[Apple 官方说明](https://support.apple.com/zh-cn/102445)

## 命令行与自定义检测

结构化扫描器向标准输出写入 JSON Lines。可以用自己的配置运行、查看检测目录，或只测所需服务。

```sh
python3 probes.py --profile /path/to/config.yaml --core /path/to/mihomo
python3 probes.py --catalog
python3 probes.py --check codex-cli --check claude-web --check openai-api
python3 probes.py --check gemini --check agy --ip
python3 probes.py --catalog-file examples/checks.json --check example-web
```

`--group` 按 Clash 策略组筛选，`--node` 按完整节点名筛选，`--limit` 控制进入 CLI 和出口复测的候选数。只选 CLI 时，候选数同样有上限。

可在 App 的 **配置与扩展 → 自定义检测 JSON** 导入目录，也可在终端用 `--catalog-file` 指定。[示例](../examples/checks.json) 包含 HTTPS URL、唯一 ID、显示名和允许的状态码。URL 不能包含账号凭据、查询参数或片段。HTTP 检测只跟随 HTTPS 跳转，并且只接受来自预期最终域名的结果。

保留 `Scan Nodes.command` 作为 Google 搜索、Gemini 网页和 `agy` 联合扫描的快捷方式。先登录 `agy`，再双击运行。也可在终端执行 `python3 scan.py`，并使用相同的配置和内核参数。用 `--model` 指定 `agy` 检测模型。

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
