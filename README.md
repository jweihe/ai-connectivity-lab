# AI Connectivity Lab

[Download for macOS](../../releases/latest) · [简体中文](docs/README.zh-CN.md)

**Compare network paths for AI tools using real service checks.** AI Connectivity Lab tests each Clash/Mihomo route against the services you use, from public web pages and APIs to authenticated CLI requests. A single scan shows which routes reach the services you selected, how long requests take, and where to investigate a failure.

![AI Connectivity Lab comparing web and API results across seven example routes](docs/images/web-api-scan.jpg)

*The screenshots use example routes and results.*

<details>
<summary>See CLI results and masked exit details</summary>

![CLI results showing a rate limit, a model reply, and a timeout beside a masked exit address](docs/images/cli-and-exit-details.png)

</details>

## What you can check

| Layer | Built-in checks | What the result tells you |
| --- | --- | --- |
| Web | Google Search, Gemini, Codex, Claude | Whether the expected page or required resource responds |
| HTTP API | OpenAI, Anthropic | Whether the endpoint responds. An expected HTTP 401 confirms reachability and requires authentication |
| CLI | Antigravity CLI (`agy`), Codex CLI, Claude Code | Whether the CLI produced a reply through the node, reported a quota or rate limit on an observed connection, or returned an error |
| Proxy exit | Country, city, ASN, VPN/proxy/hosting/Tor signals | The exit reported by the lookup service and any available network signals |

Candidates are ranked by passed checks and request latency. CLI checks and IP lookups are optional and run on a limited number of candidates. Skipped checks appear as untested. A verified quota or rate-limit response counts as reachable. An HTTP block alone gives no confirmation of the reason or of account-level eligibility. Check desktop login and conversations in the corresponding app.

## Get started on macOS

1. Download the `.dmg` from [GitHub Releases](../../releases/latest), open it, and drag **AI Connectivity Lab** into **Applications**. The release build targets Apple silicon and macOS 13 or newer. It uses an ad hoc signature. If macOS blocks the first launch, follow the steps below.
2. Open the app and choose your checks. By default, the app selects public web and API checks. Add CLI checks when you want to test a signed-in client. These checks send a short prompt and may count toward usage.
3. For ClashX Meta, the scanner looks for the active configuration and installed core. For other clients, select a YAML file with inline `proxies` and an executable Mihomo core in the advanced settings. Configurations using only `proxy-providers` need a local YAML containing the actual node definitions.
4. Start the scan and select a row to inspect the results. Enable the exit lookup when you need attribution or risk signals.

The app bundles the scanner code. It uses the Mac's Python 3.9+, Ruby and curl, plus a locally available Mihomo core. Install and sign into each CLI before enabling its check. The app interface is currently in Simplified Chinese.


### If macOS says it cannot verify the app

After downloading from the project's GitHub Releases, move the app to **Applications** before opening it.

1. Open **AI Connectivity Lab** from **Applications**. If macOS shows a warning, dismiss it.
2. Go to **System Settings → Privacy & Security**. Scroll down and click **Open Anyway** for AI Connectivity Lab.
3. Confirm **Open** when prompted. If **Open Anyway** is missing, try opening the app from **Applications** again and return to the settings page.

macOS saves an exception for this app. [Apple Support](https://support.apple.com/en-us/102445)

## Command line and custom checks

The structured scanner writes JSON Lines to standard output. Run it with your own configuration, list the catalog, or choose just the services you need.

```sh
python3 probes.py --profile /path/to/config.yaml --core /path/to/mihomo
python3 probes.py --catalog
python3 probes.py --check codex-cli --check claude-web --check openai-api
python3 probes.py --check gemini --check agy --ip
python3 probes.py --catalog-file examples/checks.json --check example-web
```

Use `--group` for a Clash policy group, `--node` for an exact node name, and `--limit` to control how many candidates reach the CLI and exit stages. If you explicitly choose only CLI checks, the candidate limit still applies.

Import a catalog through the app's advanced settings or pass `--catalog-file` in the terminal. The [example catalog](examples/checks.json) shows the HTTPS URL, unique ID, label, and accepted status codes. Each URL must be free of credentials, query parameters, and fragments. HTTP checks follow HTTPS redirects and only accept results from the expected final host.

The included `Scan Nodes.command` launcher remains a shortcut for the original Google Search, Gemini web and `agy` scan. Run it after signing into `agy`, or invoke `python3 scan.py` with the same configuration and core options. Use `--model` to override its selected model.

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
