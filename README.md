# AI Connectivity Lab

[Download for macOS](../../releases/latest) · [简体中文](docs/README.zh-CN.md)

**Compare network paths for AI tools using real service checks.** AI Connectivity Lab tests each Clash/Mihomo route against the services you use, from public web pages and APIs to authenticated CLI requests. A single scan shows which routes reach the services you selected, how long requests take, and where to investigate a failure.

![The macOS workspace showing grouped checks, a ranked table, and the selected route’s results](docs/images/route-workspace.jpg)

*Offline demo with example routes and results.*

## What you can check

| Layer | Built-in checks | What the result tells you |
| --- | --- | --- |
| Web | Google Search, Gemini, Codex, Claude | Whether the expected page or required resource responds |
| HTTP API | OpenAI, Anthropic | Whether the endpoint responds. An expected HTTP 401 confirms reachability and requires authentication |
| CLI | Antigravity CLI (`agy`), Codex CLI, Claude Code | Whether the CLI produced a reply through the node, reported a quota or rate limit on an observed connection, or returned an error |
| Proxy exit | Country, city, ASN, VPN/proxy/hosting/Tor signals | The exit reported by the lookup service and any available network signals |

Candidates are ranked by passed checks and request latency. CLI checks and IP lookups are optional and run on a limited number of candidates. Skipped checks appear as untested. A verified quota or rate-limit response counts as reachable. An HTTP block alone gives no confirmation of the reason or of account-level eligibility. Check desktop login and conversations in the corresponding app.

### Exit signals and Claude

Enable exit lookup to see the IPQuery network flags, how many classifications were available, and the provider's risk score when present. An exit can be flagged, have no listed matches, or have incomplete or unavailable data. The score is a provider signal, and account enforcement depends on the platform and account. [IPQuery field reference](https://ipquery.io/developers/fields)

Choose **Claude 专项** in the app or run `ai-connectivity scan --preset claude --ip` for Claude web, the unauthenticated Anthropic API and optional exit data. Select Claude Code separately or add `--check claude-cli` to test a signed-in client. API authentication errors, rate limits and denied requests have different meanings. [Anthropic errors](https://platform.claude.com/docs/en/api/errors)

## Get started on macOS

1. Download the `.dmg` from [GitHub Releases](../../releases/latest), open it, and drag **AI Connectivity Lab** into **Applications**. The release build targets Apple silicon and macOS 13 or newer. It uses an ad hoc signature. If macOS blocks the first launch, follow the steps below.
2. Open the app and use **打开离线示例** to try the interface, or choose your checks. By default, the app selects public web and API checks. Add CLI checks when you want to test a signed-in client. These checks send a short prompt and may count toward usage.
3. For ClashX Meta, the scanner looks for the active configuration and installed core. For other clients, select a YAML file with inline `proxies` and an executable Mihomo core in the advanced settings. Configurations using only `proxy-providers` need a local YAML containing the actual node definitions.
4. Start the scan. Search or filter the routes, inspect individual results on the right, and export a JSON report if needed. Enable exit lookup when you need attribution or risk signals.

The app bundles the scanner code. Live scans require Python 3.9+, curl and a locally available Mihomo core. YAML input uses Ruby. JSON configuration files can be used directly. Install and sign into each CLI before enabling its check. The app interface is currently in Simplified Chinese.


### If macOS says it cannot verify the app

After downloading from the project's GitHub Releases, move the app to **Applications** before opening it.

1. Open **AI Connectivity Lab** from **Applications**. If macOS shows a warning, dismiss it.
2. Go to **System Settings → Privacy & Security**. Scroll down and click **Open Anyway** for AI Connectivity Lab.
3. Confirm **Open** when prompted. If **Open Anyway** is missing, try opening the app from **Applications** again and return to the settings page.

macOS saves an exception for this app. [Apple Support](https://support.apple.com/en-us/102445)

## CLI and Python

Install the CLI and Python package from a checkout with Python 3.9 or later.

```sh
python3 -m pip install .
ai-connectivity demo
ai-connectivity doctor --profile /path/to/config.yaml --core /path/to/mihomo
ai-connectivity checks
ai-connectivity scan --profile /path/to/config.yaml --core /path/to/mihomo
ai-connectivity scan --check gemini --check agy --ip --format csv -o report.csv
```

`demo` uses offline examples. `doctor` checks local dependencies and configuration without contacting the AI services. The scan supports `--group`, repeatable `--node` and `--check`, and `--limit` for the number of CLI and exit checks. Use `--format json` for a complete report or `--format jsonl` for streamed events.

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

Use `on_event` for progress updates and pass a `threading.Event` as `cancel` to stop a scan and collect partial results. `ScanReport` also exposes `as_dict()` and `to_csv()`. The macOS export uses the same JSON report shape.

Use **管理自定义检测** in the app to add, edit, or remove HTTPS checks. The app saves checks locally and imports and exports the same JSON catalog used by the CLI and Python API. For example, pass `--catalog-file examples/checks.json` in the CLI. The [example catalog](examples/checks.json) specifies an HTTPS URL without credentials, query parameters or fragments, a unique ID, a label, and accepted status codes. The original `probes.py` JSON Lines entry point and `Scan Nodes.command` launcher are also available.

## Privacy and routing

- The scanner creates a temporary Mihomo instance on loopback. It leaves the system proxy, TUN, selected node and source configuration untouched. Temporary node configuration is removed when the scan exits normally or is cancelled.
- The normal destination sees your proxy exit IP. Optional exit lookup sends a request through that exit to [IPQuery](https://ipquery.io/developers). If that service is unreachable, Cloudflare Trace can provide the masked address and country without risk data. Risk signals come from the lookup provider and cannot certify IP reputation, residential status or platform eligibility. [IPQuery methodology](https://ipquery.io/sources)
- Node names appear in the local results and CLI JSON. Review outputs before sharing. Example catalogs and templates contain generic values only.

### Optional per-app routing

Use [ProxyBridge](https://proxybridge.interceptsuite.com/docs/installation-macos/) if you want to route individual desktop apps through your local SOCKS5 proxy. The [example profile](profiles/gemini-antigravity.pbprofile) targets only the Gemini and Antigravity desktop apps and their listed helpers. It forwards TCP 443 to `127.0.0.1:7890` and leaves DNS integration off. Match the SOCKS5 port and app paths to your installation, then confirm the rules in ProxyBridge's **Connections** view. The scan itself does not require this profile.

## Build and test

```sh
python3 -m unittest -v
./macos/build.sh
```

The build script creates `build/AI Connectivity Lab.app` for the current architecture, signs it locally, and verifies the bundled probe catalog. Set `SDKROOT` if the default macOS SDK and Swift toolchain are incompatible.

Run `./macos/package.sh` after building to create the `.dmg` in the build directory.
