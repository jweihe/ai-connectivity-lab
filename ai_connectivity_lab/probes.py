"""Structured connectivity probes for the macOS app and terminal."""
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlencode, urlsplit

from . import engine as scan

SERVICES = {
    'google': {'label': 'Google 搜索', 'kind': 'web'},
    'gemini': {'label': 'Gemini 网页', 'kind': 'web'},
    'agy': {'label': 'Antigravity CLI', 'kind': 'cli'},
    'codex-web': {'label': 'Codex 网页', 'kind': 'web', 'url': 'https://chatgpt.com/codex', 'statuses': [200]},
    'claude-web': {'label': 'Claude 网页', 'kind': 'web', 'url': 'https://claude.ai/', 'statuses': [200]},
    'openai-api': {'label': 'OpenAI API', 'kind': 'web', 'url': 'https://api.openai.com/v1/models', 'statuses': [200, 401]},
    'anthropic-api': {'label': 'Anthropic API', 'kind': 'web', 'url': 'https://api.anthropic.com/v1/models', 'statuses': [200, 401]},
    'codex-cli': {'label': 'Codex CLI', 'kind': 'cli'},
    'claude-cli': {'label': 'Claude Code CLI', 'kind': 'cli'},
}
DEFAULT_CHECKS = ('google', 'gemini', 'codex-web', 'claude-web', 'openai-api', 'anthropic-api')
PRESETS = {'claude': ('claude-web', 'anthropic-api')}
PASS = {'pass', 'limited'}
IP_URL = 'https://api.ipquery.io/?format=json'
TRACE_URL = 'https://www.cloudflare.com/cdn-cgi/trace'


def emit(event, **fields):
    print(json.dumps(dict(event=event, **fields), ensure_ascii=False), flush=True)


def result(state, detail, seconds=None):
    return {'state': state, 'detail': detail, 'seconds': round(seconds, 2) if seconds is not None else None}


def catalog(path=None):
    rows = dict(SERVICES)
    if path is None:
        return rows
    if path.stat().st_size > 65_536:
        raise ValueError('自定义检测文件不能超过 64 KB。')
    extra = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(extra, list) or len(extra) > 30:
        raise ValueError('自定义检测文件应是最多 30 项的 JSON 数组。')
    for entry in extra:
        ident, label, url = (entry[k] for k in ('id', 'label', 'url'))
        target = urlsplit(url)
        if ident in rows or not re.fullmatch(r'[a-z][a-z0-9-]{0,39}', ident):
            raise ValueError('自定义检测 ID 无效或重复。')
        if target.scheme != 'https' or not target.hostname or target.username or target.password:
            raise ValueError('检测 URL 必须是无凭据的 HTTPS 地址。')
        if target.query or target.fragment:
            raise ValueError('自定义检测 URL 请使用不带查询参数的地址。')
        codes = entry.get('statuses', [200])
        if not codes or any(type(code) is not int or not 200 <= code <= 499 for code in codes):
            raise ValueError('statuses 应为 200–499 的 HTTP 状态码数组。')
        rows[ident] = {'label': str(label)[:80], 'kind': 'web', 'url': url, 'statuses': codes}
    return rows


def web_check(ident, spec, port, query):
    if ident == 'google':
        url = 'https://www.google.com/search?' + urlencode({'q': query})
        elapsed = scan.google(port, url)
        if elapsed is None:
            return result('fail', '搜索页不可达或跳转到其它域名')
        return result('pass', '搜索页直达', elapsed)
    if ident == 'gemini':
        elapsed = scan.gemini_page(port, check_asset=True)
        if elapsed is None:
            return result('fail', 'Gemini 页面或主资源未通过')
        return result('pass', '网页与主资源可访问', elapsed)
    status, elapsed, location = scan.curl(port, spec['url'])
    expected_host = urlsplit(spec['url']).hostname
    if not status:
        return result('fail', '连接未完成')
    if location.split('/', 1)[0] != expected_host:
        return result('fail', '跳转到其它域名', elapsed)
    if status in spec['statuses']:
        return result('pass', f'HTTP {status}' + (' · 服务可达，需认证' if status == 401 else ''), elapsed)
    if status in (403, 451):
        return result('blocked', f'HTTP {status} · 访问受限', elapsed)
    if status == 429:
        return result('limited', 'HTTP 429 · 服务响应限流', elapsed)
    return result('fail', f'HTTP {status}', elapsed)


def executable(name):
    installed = Path.home() / '.local/bin' / name
    return str(installed) if os.access(installed, os.X_OK) else shutil.which(name)


def backend_host(ident, host):
    domains = ('openai.com', 'chatgpt.com') if ident == 'codex-cli' else ('anthropic.com', 'claude.ai')
    return any(host == suffix or host.endswith('.' + suffix) for suffix in domains)


def cli_state(text, success, token, observed):
    if success and any(line.strip() == token for line in text.splitlines()):
        return ('pass', '模型已回复') if observed else ('unknown', '收到回复，官方出口未核实')
    text = text.lower()
    if re.search(r'unsupported[_ -](?:country|region|location)|location is not supported|country.*not supported|region.*not supported', text):
        return 'blocked', '地区不受支持'
    if re.search(r'login required|not logged in|unauthenticated|authentication required|not authenticated|(?:invalid|missing) api key|(?:status|code|http)[ :="(]{0,5}401\b', text):
        return 'unknown', '需要登录或更新认证'
    if re.search(r'resource_exhausted|rate[_ -]limit|quota (?:exceeded|reached)|(?:status|code|http)[ :={"(]{0,5}429\b', text):
        return ('limited', '后端已连通，当前限流') if observed else ('unknown', '出现限流，官方出口未核实')
    return 'fail', '没有可确认的模型回复'


def cli_check(ident, name, port, api, cwd, model, cancel):
    binary = executable({'agy': 'agy', 'codex-cli': 'codex', 'claude-cli': 'claude'}[ident])
    if not binary:
        return result('unknown', '未找到已安装的 CLI')
    if ident == 'agy':
        seconds, detail = scan.check_agy(binary, name, port, api, cwd, model, cancel)
        state = 'pass' if seconds is not None else 'fail'
        if '地区' in detail:
            state = 'blocked'
        elif seconds is not None and '限' in detail:
            state = 'limited'
        elif seconds is None and ('登录' in detail or '未核实' in detail or '没有观测' in detail or '未确认' in detail):
            state = 'unknown'
        return result(state, detail, seconds)

    token = 'ROUTE_CHECK_' + secrets.token_hex(4)
    prompt = f'Reply with exactly {token}. Do not use tools or access files.'
    if ident == 'codex-cli':
        args = [binary, 'exec', '--ephemeral', '--skip-git-repo-check', '--sandbox', 'read-only',
                '-c', 'mcp_servers={}', '-c', 'project_doc_max_bytes=0',
                '-c', 'features.shell_tool=false', prompt]
    else:
        args = [binary, '--print', '--no-session-persistence', '--tools', '', '--strict-mcp-config',
                '--mcp-config', '{"mcpServers":{}}', '--setting-sources', '', prompt]
    env = {key: value for key, value in os.environ.items()
           if key.lower() not in {'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy'}}
    proxy = f'http://127.0.0.1:{port}'
    env.update(HTTP_PROXY=proxy, HTTPS_PROXY=proxy, NO_PROXY='127.0.0.1,localhost,::1', NO_COLOR='1')
    sent = time.monotonic()
    observed = False
    with tempfile.TemporaryFile(mode='w+t', encoding='utf-8', errors='replace') as out:
        process = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=out, stderr=out)
        try:
            while process.poll() is None and time.monotonic() - sent < 28 and not cancel.is_set():
                if not observed:
                    try:
                        observed = any(name in row['chains'] and backend_host(ident, row['metadata'].get('host') or '')
                                       for row in api('/connections').get('connections') or [])
                    except (OSError, ValueError):
                        pass
                cancel.wait(.2)
        finally:
            interrupted = process.poll() is None
            scan.stop(process)
        out.seek(0)
        text = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', out.read())
    state, detail = cli_state(text, process.returncode == 0, token, observed)
    if interrupted and state == 'fail':
        state, detail = 'unknown', 'CLI 请求在等待时限内未完成'
    return result(state, detail, time.monotonic() - sent)


def masked_ip(value):
    addr = ipaddress.ip_address(value)
    if addr.version == 4:
        return '.'.join(str(addr).split('.')[:2] + ['×', '×'])
    return ':'.join(addr.exploded.split(':')[:3]) + ':…'


def inspect_ip(port):
    status, _, page = scan.curl(port, IP_URL, keep_body=True)
    if status == 200 and urlsplit(page[0]).hostname == 'api.ipquery.io':
        try:
            data = json.loads(page[1])
            location = data['location'] or {}
            isp = data['isp'] or {}
            risk = data.get('risk') or {}
            flags = {'is_datacenter': '机房', 'is_vpn': 'VPN', 'is_proxy': '代理', 'is_tor': 'Tor'}
            signals = [label for key, label in flags.items() if risk.get(key) is True]
            coverage = sum(type(risk.get(key)) is bool for key in flags)
            assessment = 'flagged' if signals else 'no_flags' if coverage == len(flags) else 'partial'
            if not signals:
                signals = ['未命中已查询标记'] if assessment == 'no_flags' else ['风险标记缺失']
            score = risk.get('risk_score')
            score = score if type(score) is int and 0 <= score <= 100 else None
            return {'state': 'pass', 'ip': masked_ip(data['ip']), 'country': str(location.get('country_code') or ''),
                    'city': str(location.get('city') or '')[:80], 'asn': str(isp.get('asn') or '')[:24],
                    'signals': signals, 'source': 'IPQuery', 'assessment': assessment,
                    'checked_flags': coverage, 'risk_score': score}
        except (KeyError, TypeError, ValueError, AttributeError):
            pass
    status, _, trace = scan.curl(port, TRACE_URL, keep_body=True)
    if status == 200 and urlsplit(trace[0]).hostname == 'www.cloudflare.com':
        values = dict(line.split('=', 1) for line in trace[1].splitlines() if '=' in line)
        try:
            country = values['loc']
            if not re.fullmatch(r'[A-Z]{2}', country):
                raise ValueError('Unexpected country code')
            return {'state': 'pass', 'ip': masked_ip(values['ip']), 'country': country,
                    'signals': ['风险标记未取得'], 'source': 'Cloudflare', 'assessment': 'unavailable', 'checked_flags': 0}
        except (KeyError, ValueError):
            pass
    return {'state': 'unknown', 'detail': '出口查询不可用', 'assessment': 'unavailable'}


def web_latency(checks):
    times = [check['seconds'] for ident, check in checks.items()
             if SERVICES.get(ident, {}).get('kind') != 'cli' and check['state'] in PASS
             and check.get('seconds') is not None]
    return sum(times) / len(times) if times else None


def candidate_order(row):
    name, _, checks = row
    passed = sum(check['state'] in PASS for check in checks.values())
    latency = web_latency(checks)
    return -passed, latency if latency is not None else float('inf'), name.casefold(), name


def run(args, services, *, emit=emit, cancel=None):
    cancel = threading.Event() if cancel is None else cancel
    preset = getattr(args, 'preset', None)
    if preset is not None and preset not in PRESETS:
        raise ValueError('Unknown preset: ' + str(preset))
    chosen = (*PRESETS.get(preset, ()), *(args.check or ()))
    active = list(dict.fromkeys(chosen or DEFAULT_CHECKS))
    if unknown := set(active) - services.keys():
        raise ValueError('Unknown checks: ' + ', '.join(sorted(unknown)))
    if cancel.is_set():
        emit('start', total=0, checks=active)
        return 130
    if not args.profile.is_file():
        raise RuntimeError('Mihomo profile not found. Choose a local configuration file.')
    if not args.core.is_file() or not os.access(args.core, os.X_OK):
        raise RuntimeError('Mihomo executable not found. Choose a local Mihomo core.')
    if not shutil.which('curl'):
        raise RuntimeError('curl is required for HTTP checks.')
    profile = scan.read_profile(args.profile)
    proxies = scan.select_proxies(profile, args.group)
    if args.node:
        wanted = set(args.node)
        if wanted - {p['name'] for p in proxies}:
            raise ValueError('One or more requested nodes were not found in the selected profile or group.')
        proxies = [p for p in proxies if p['name'] in wanted]
    if not proxies:
        raise RuntimeError('配置里没有可测试的内联节点。')
    web = [i for i in active if services[i]['kind'] == 'web']
    cli = [i for i in active if services[i]['kind'] == 'cli']
    emit('start', total=len(proxies), checks=active)
    with scan.isolated_core(args.core, profile, proxies) as (nodes, api, cwd):
        def first_pass(node):
            name, port = node
            checks = {}
            for ident in web:
                if cancel.is_set():
                    break
                checks[ident] = web_check(ident, services[ident], port, args.query)
            return name, port, checks

        with ThreadPoolExecutor(max_workers=16) as pool:
            pending = [pool.submit(first_pass, node) for node in nodes]
            completed = []
            for done in as_completed(pending):
                if cancel.is_set():
                    break
                name, port, checks = done.result()
                completed.append((name, port, checks))
                emit('node', name=name, checks=checks)
                emit('progress', count=len(completed), total=len(nodes), phase='web')
        if cancel.is_set():
            return 130

        completed.sort(key=candidate_order)
        final = completed[:args.limit]
        if cli or args.ip:
            def finish(row):
                name, port, first = row
                checks = dict(first)
                for ident in cli:
                    if cancel.is_set():
                        break
                    checks[ident] = cli_check(ident, name, port, api, cwd, args.model, cancel)
                geo = inspect_ip(port) if args.ip and not cancel.is_set() else None
                return name, checks, geo

            with ThreadPoolExecutor(max_workers=3) as pool:
                pending = [pool.submit(finish, row) for row in final]
                for count, future in enumerate(as_completed(pending), 1):
                    if cancel.is_set():
                        break
                    name, checks, geo = future.result()
                    emit('node', name=name, checks=checks, geo=geo)
                    emit('progress', count=count, total=len(final), phase='verify')
        if cancel.is_set():
            return 130
    emit('done', tested=len(completed))
    return 0


def default_core():
    return scan.CLASH_CORE if os.access(scan.CLASH_CORE, os.X_OK) else Path(shutil.which('mihomo') or scan.CLASH_CORE)


def catalog_event(services):
    return [dict(id=k, label=v['label'], kind=v['kind'], enabled_by_default=k in DEFAULT_CHECKS)
            for k, v in services.items()]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--profile', type=Path, default=scan.default_profile())
    parser.add_argument('--core', type=Path, default=default_core())
    parser.add_argument('--group')
    parser.add_argument('--node', action='append')
    parser.add_argument('--check', action='append')
    parser.add_argument('--preset', choices=PRESETS)
    parser.add_argument('--model')
    parser.add_argument('--query', default='connection test')
    parser.add_argument('--limit', type=int, default=6, choices=range(1, 13))
    parser.add_argument('--ip', action='store_true', help='向 IPQuery 查询出口，仅输出脱敏 IP')
    parser.add_argument('--catalog', action='store_true')
    parser.add_argument('--demo', action='store_true')
    parser.add_argument('--catalog-file', type=Path)
    args = parser.parse_args()
    args.profile = args.profile.expanduser().resolve()
    args.core = args.core.expanduser().resolve()
    cancel = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: cancel.set())
    signal.signal(signal.SIGINT, lambda *_: cancel.set())
    try:
        services = catalog(args.catalog_file)
        if args.catalog:
            emit('catalog', services=catalog_event(services))
            return 0
        if args.demo:
            from .demo import demo_events
            demo_events(emit)
            return 0
        return run(args, services, cancel=cancel)
    except (RuntimeError, ValueError, OSError, TypeError, KeyError, subprocess.TimeoutExpired) as error:
        emit('error', message=str(error) if type(error) in (RuntimeError, ValueError) and not isinstance(error, json.JSONDecodeError) else '无法读取配置或完成检测。')
        return 1


if __name__ == '__main__':
    sys.exit(main())
