import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import ProxyHandler, Request, build_opener
from html import unescape
import json
import os
import plistlib
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time

CLASH_CONFIG_DIR = Path.home() / '.config/clash.meta'
CLASH_PREFERENCES = Path.home() / 'Library/Preferences/com.metacubex.ClashX.meta.plist'
CLASH_CORE = Path.home() / ('Library/Application Support/com.metacubex.ClashX.meta/'
                            '.private_core/com.metacubex.ClashX.ProxyConfigHelper.meta')
GEMINI_URL = 'https://gemini.google.com/'
GEMINI_ASSET_HOSTS = {'gemini.gstatic.com', 'www.gstatic.com'}
GEMINI_SCRIPT = re.compile(r'''<script\b[^>]*\bsrc=["']([^"']+)''', re.I)
OAUTH_URL = 'https://oauth2.googleapis.com/token'
MAX_RECOMMENDATIONS = 3
BACKEND_HOSTS = {
    'daily-cloudcode-pa.googleapis.com', 'aicode.googleapis.com',
    'cloudaicompanion.googleapis.com',
}


def default_profile():
    try:
        with CLASH_PREFERENCES.open('rb') as file:
            name = plistlib.load(file).get('selectConfigName')
    except (OSError, plistlib.InvalidFileException):
        name = None
    if isinstance(name, str) and name and Path(name).name == name:
        for candidate in (name, f'{name}.yaml', f'{name}.yml'):
            path = CLASH_CONFIG_DIR / candidate
            if path.suffix in ('.yaml', '.yml') and path.is_file():
                return path
    return CLASH_CONFIG_DIR / 'config.yaml'


def read_profile(path):
    text = path.read_text(encoding='utf-8-sig')
    try:
        cfg = json.loads(text)
    except json.JSONDecodeError:
        pass
    else:
        if not isinstance(cfg, dict):
            raise RuntimeError('Clash 配置的根节点必须是映射。')
        return cfg

    binary = shutil.which('ruby')
    if not binary:
        raise RuntimeError('读取 YAML 需要 Ruby。也可以使用 JSON 格式的 Mihomo 配置。')
    ruby = "puts JSON.generate(YAML.safe_load(File.read(ARGV.fetch(0)), aliases: true))"
    process = subprocess.run([binary, '-ryaml', '-rjson', '-e', ruby, str(path)],
                             capture_output=True, text=True, timeout=8)
    if process.returncode:
        raise RuntimeError('读取 Clash YAML 配置失败，请检查文件和系统 Ruby。')
    profile = json.loads(process.stdout)
    if not isinstance(profile, dict):
        raise RuntimeError('Clash YAML 的根节点必须是映射。')
    return profile


def available_ports(count):
    sockets = [socket.socket() for _ in range(count)]
    try:
        for sock in sockets:
            sock.bind(('127.0.0.1', 0))
        return [sock.getsockname()[1] for sock in sockets]
    finally:
        for sock in sockets:
            sock.close()


def controller(port, secret, timeout=1):
    opener = build_opener(ProxyHandler({}))

    def read(path):
        request = Request(f'http://127.0.0.1:{port}{path}',
                          headers={'Authorization': f'Bearer {secret}'} if secret else {})
        with opener.open(request, timeout=timeout) as response:
            return json.load(response)

    return read


def curl(port, url, *, oauth=False, keep_body=False, head=False):
    cmd = ['curl', '-q', '--silent', '--show-error', '--noproxy', '',
           '--proto', '=https', '--proto-redir', '=https',
           '--proxy', f'http://127.0.0.1:{port}', '--connect-timeout', '5', '--max-time', '8',
           '--write-out', '\n%{http_code}\t%{time_total}\t%{url_effective}']
    if oauth:
        # Missing token on purpose. A structured OAuth error confirms the endpoint was reached.
        cmd += ['--data', 'grant_type=refresh_token']
    else:
        cmd += ['--location', '--max-redirs', '4']
        if head:
            cmd += ['--head']
        if keep_body:
            cmd += ['--max-filesize', '3145728']
        else:
            cmd += ['--output', os.devnull]
    result = subprocess.run([*cmd, url], capture_output=True, text=True, errors='replace')
    if result.returncode:
        return 0, 0.0, ''
    body, _, metrics = result.stdout.rpartition('\n')
    try:
        code, elapsed, effective_url = metrics.split('\t', 2)
        code, elapsed = int(code), float(elapsed)
    except ValueError:
        return 0, 0.0, ''
    if oauth:
        try:
            endpoint_error = json.loads(body).get('error', '')
        except (ValueError, AttributeError):
            endpoint_error = ''
        return code, elapsed, endpoint_error
    effective = urlsplit(effective_url)
    location = f'{effective.hostname}{effective.path}'
    if keep_body:
        return code, elapsed, (effective_url, body)
    return code, elapsed, location


def google(port, search_url):
    status, seconds, location = curl(port, search_url)
    if status == 200 and location == 'www.google.com/search':
        return seconds
    return None


def gemini_page(port, *, check_asset=False):
    status, seconds, page = curl(port, GEMINI_URL, keep_body=True)
    if status != 200:
        return None
    url, html = page
    target = urlsplit(url)
    if target.hostname != 'gemini.google.com' or target.path not in ('/', '/app', '/app/'):
        return None
    assets = []
    for match in GEMINI_SCRIPT.findall(html):
        asset = urljoin(url, unescape(match))
        info = urlsplit(asset)
        if (info.scheme == 'https' and info.hostname in GEMINI_ASSET_HOSTS
                and ('BardChatUi' in info.path or '/boq-bard-web/islands/' in info.path)):
            assets.append(asset)
    if not assets:
        return None
    if check_asset:
        asset_status, _, asset_url = curl(port, assets[0], head=True)
        if asset_status != 200 or asset_url.split('/', 1)[0] not in GEMINI_ASSET_HOSTS:
            return None
    return seconds


def initial_web_check(port, search_url):
    search = google(port, search_url)
    if search is None:
        return None
    gemini = gemini_page(port)
    if gemini is not None:
        return search, gemini
    return None


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def check_agy(agy, name, port, api, cwd, model, cancel=None):
    challenge = 'AGY_CHECK_' + secrets.token_hex(4)
    env = {key: value for key, value in os.environ.items()
           if key.lower() not in {'http_proxy', 'https_proxy', 'all_proxy', 'no_proxy'}}
    proxy = f'http://127.0.0.1:{port}'
    env.update(HTTP_PROXY=proxy, HTTPS_PROXY=proxy, NO_PROXY='localhost,127.0.0.1,::1', NO_COLOR='1')
    args = [agy, '--mode', 'plan', '--disable-slash-commands', '--print-timeout', '21s']
    if model:
        args.extend(('--model', model))
    args.extend(('-p', f'Reply with exactly {challenge}. Do not use any tools.'))
    started = time.monotonic()
    backend_seen = False
    with tempfile.TemporaryFile(mode='w+t', encoding='utf-8', errors='replace') as output:
        process = subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                   stdout=output, stderr=output)
        try:
            while (process.poll() is None and time.monotonic() - started < 26
                   and (cancel is None or not cancel.is_set())):
                if not backend_seen:
                    try:
                        backend_seen = any(
                            name in row['chains'] and row['metadata'].get('host') in BACKEND_HOSTS
                            for row in api('/connections').get('connections') or [])
                    except (OSError, ValueError):
                        pass
                time.sleep(.18)
        finally:
            stop(process)
        output.seek(0)
        text = re.sub(r'\x1b\[[0-?]*[ -/]*[@-~]', '', output.read())
    reachable, status = agy_outcome(process.returncode, text, challenge, backend_seen)
    return (round(time.monotonic() - started, 1) if reachable else None), status


def agy_outcome(returncode, text, challenge, backend_seen):
    if returncode == 0 and any(line.strip() == challenge for line in text.splitlines()):
        if backend_seen:
            return True, 'agy 已回复'
        return False, '没有观测到该节点的 agy 后端连接'
    text = text.lower()
    if re.search(r'user location is not supported|unsupported[_ -](?:location|country|region)'
                 r'|not available in your (?:location|country|region)', text):
        return False, '地区不受支持'
    if re.search(r'login required|not logged in|unauthenticated|sign in to continue', text):
        return False, 'agy 需要登录'
    if re.search(r'resource_exhausted|quota (?:exceeded|reached)|rate[ -]limit(?:ed| exceeded)'
                 r'|(?:status|code|http)[ :={"(]{0,5}429\b', text):
        if backend_seen:
            return True, 'agy 已连通（配额或请求频率受限）'
        return False, 'agy 返回限流信息，未核实该节点的后端连接'
    return False, 'agy 连接未确认（可能超时）'


def verify(agy, candidate, api, cwd, search_url, model):
    name, port, first_search, first_gemini = candidate
    second_search = google(port, search_url)
    if second_search is None:
        return None, 'Google 第二次访问未通过'
    second_gemini = gemini_page(port, check_asset=True)
    if second_gemini is None:
        return None, 'Gemini 网页或主脚本复测未通过'
    code, _, reason = curl(port, OAUTH_URL, oauth=True)
    if code not in (400, 401) or reason not in {
        'invalid_request', 'invalid_grant', 'invalid_client', 'unsupported_grant_type'
    }:
        return None, 'Google OAuth 接口未通过'
    seconds, agy_status = check_agy(agy, name, port, api, cwd, model)
    if seconds is None:
        return None, agy_status
    return ((first_search + second_search) / 2, (first_gemini + second_gemini) / 2, seconds), agy_status


def priority(candidate):
    name, _, google_seconds, gemini_seconds = candidate
    return gemini_seconds, google_seconds, name.casefold(), name


def scan(agy, nodes, api, cwd, search_url, model):
    print(f'\n正在检查 {len(nodes)} 个节点的 Google 搜索和 Gemini 网页…', flush=True)
    candidates = []
    with ThreadPoolExecutor(max_workers=18) as pool:
        pending = {pool.submit(initial_web_check, port, search_url): (name, port) for name, port in nodes}
        for completed, future in enumerate(as_completed(pending), start=1):
            timings = future.result()
            if timings is not None:
                candidates.append((*pending[future], *timings))
            if completed % 12 == 0 or completed == len(nodes):
                print(f'  {completed}/{len(nodes)} 已检测，{len(candidates)} 个同时通过 Google 和 Gemini 网页', flush=True)
    if not candidates:
        print('\n这轮没有节点同时通过 Google 搜索和 Gemini 网页。', flush=True)
        return 1

    candidates.sort(key=priority)
    print('\n正在复测两站、检查 Gemini 主脚本和 OAuth，再发送 agy 测试消息…', flush=True)
    matches = []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for offset in range(0, len(candidates), 3):
            batch = candidates[offset:offset + 3]
            pending = {pool.submit(verify, agy, candidate, api, cwd, search_url, model): candidate for candidate in batch}
            failures = []
            for future in as_completed(pending):
                candidate = pending[future]
                result, issue = future.result()
                if result is None:
                    print(f'  × {candidate[0]} · {issue}', flush=True)
                    failures.append(issue)
                else:
                    print(f'  ✓ {candidate[0]} · Google、Gemini 网页通过 · {issue}', flush=True)
                    matches.append((candidate, result, issue))
            if len(matches) >= MAX_RECOMMENDATIONS:
                break
            if failures and len(failures) == len(batch) and len(set(failures)) == 1:
                if failures[0] == 'agy 需要登录':
                    break

    if not matches:
        print('\n这轮没有同时通过三项的节点。', flush=True)
        print('已通过两项网页初筛、agy 未确认：' + '、'.join(row[0] for row in candidates[:3]), flush=True)
        return 1
    matches.sort(key=lambda row: priority((*row[0][:2], *row[1][:2])))
    print('\n检测结果', flush=True)
    for idx, ((name, _, _, _), (web, gemini, model), agy_status) in enumerate(matches[:MAX_RECOMMENDATIONS]):
        label = '首选' if idx == 0 else '备用'
        if agy_status == 'agy 已回复':
            agy_status += f' {model:.1f}s'
        print(f'  {label}  {name}   Google {web:.1f}s · Gemini 网页 {gemini:.1f}s · {agy_status}', flush=True)
    print('\n在 Clash 负责 Google 流量的策略组选择首选。Gemini 网页结果供桌面 App 连通性参考。', flush=True)
    return 0


def select_proxies(profile, group_name):
    proxies = {node['name']: node for node in (profile.get('proxies') or [])}
    if not proxies:
        raise RuntimeError('这份配置没有内联 proxies。请使用包含节点定义的本地 YAML。')
    if not group_name:
        names = proxies
    else:
        groups = {group['name']: group for group in (profile.get('proxy-groups') or [])}
        if group_name not in groups:
            raise RuntimeError(f'配置中找不到策略组：{group_name}')
        names = {}
        visited = set()
        pending = [group_name]
        while pending:
            name = pending.pop()
            if name in visited:
                continue
            visited.add(name)
            if name in proxies:
                names[name] = None
            elif name in groups:
                pending.extend(reversed(groups[name].get('proxies') or []))
    return [proxies[name] for name in names
            if not re.search(r'到期时间|剩余流量|subscription expi', name, re.I)]


def scan_profile(agy, args):
    print(f'检测配置：{args.profile.name}', flush=True)
    print(f'agy 探测模型：{args.model or "CLI 当前默认模型"}', flush=True)
    if not args.profile.is_file():
        raise RuntimeError('找不到 Clash 配置。请传入 --profile /path/to/profile.yaml。')
    if not args.core.is_file() or not os.access(args.core, os.X_OK):
        raise RuntimeError('找不到可执行的 Mihomo 内核。请通过 --core 指定内核。')
    profile = read_profile(args.profile)
    proxies = select_proxies(profile, args.group)
    if not proxies:
        raise RuntimeError('该策略组没有可测试的内联节点。')
    search_url = 'https://www.google.com/search?' + urlencode({'q': args.query})

    with isolated_core(args.core, profile, proxies) as (nodes, api, cwd):
        return scan(agy, nodes, api, cwd, search_url, args.model)


@contextmanager
def isolated_core(core, profile, proxies):
    ports = available_ports(len(proxies) + 1)
    control_port = ports.pop()
    nodes = list(zip((p['name'] for p in proxies), ports))
    secret = secrets.token_hex(16)
    api = controller(control_port, secret)
    dns = {k: v for k, v in (profile.get('dns') or {}).items() if k != 'listen'}
    # The isolated instance has no rule providers. Retain ordinary domain policies.
    if 'nameserver-policy' in dns:
        dns['nameserver-policy'] = {k: v for k, v in dns['nameserver-policy'].items()
                                    if not re.search(r'rule-set:|geosite:', k, re.I)}
    config = {
        'allow-lan': False, 'mode': 'rule', 'log-level': 'warning',
        'ipv6': profile.get('ipv6', True), 'dns': dns,
        'tcp-concurrent': profile.get('tcp-concurrent', False),
        'external-controller': f'127.0.0.1:{control_port}', 'secret': secret,
        'profile': {'store-selected': False}, 'proxies': proxies,
        'listeners': [{'name': f'check-{idx}', 'type': 'http', 'listen': '127.0.0.1',
                       'port': port, 'proxy': name} for idx, (name, port) in enumerate(nodes)],
        'rules': ['MATCH,REJECT'],
    }
    with tempfile.TemporaryDirectory(prefix='clash-node-check-') as folder:
        temp = Path(folder)
        config_file = temp / 'config.yaml'
        config_file.touch(mode=0o600)
        config_file.write_text(json.dumps(config, ensure_ascii=False), encoding='utf-8')
        cwd = temp / 'cli-check'
        cwd.mkdir()
        process = subprocess.Popen([str(core), '-d', folder, '-f', str(config_file)],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            for _ in range(35):
                if process.poll() is not None:
                    break
                try:
                    api('/version')
                except (OSError, ValueError):
                    time.sleep(.1)
                else:
                    yield nodes, api, cwd
                    return
            raise RuntimeError('临时 Clash 内核未能启动。请确认节点 YAML 与 Mihomo 内核兼容。')
        finally:
            stop(process)


def main():
    parser = argparse.ArgumentParser(description='用隔离的 Mihomo 检测 Google、Gemini 和 agy。')
    parser.add_argument('--profile', type=Path, default=default_profile(), help='节点 YAML，默认读取 ClashX Meta 当前配置')
    core = CLASH_CORE if os.access(CLASH_CORE, os.X_OK) else Path(shutil.which('mihomo') or CLASH_CORE)
    parser.add_argument('--core', type=Path, default=core, help='Mihomo 内核路径')
    parser.add_argument('--group', help='只检测指定策略组里的内联节点，支持嵌套组')
    parser.add_argument('--model', help='agy 检测模型 ID，默认使用 CLI 当前模型')
    parser.add_argument('--query', default='connection test', help='Google 搜索测试词')
    args = parser.parse_args()
    args.profile = args.profile.expanduser().resolve()
    args.core = args.core.expanduser().resolve()
    print('AI Connectivity Lab · 节点检测', flush=True)
    default_agy = Path.home() / '.local/bin/agy'
    agy = str(default_agy) if os.access(str(default_agy), os.X_OK) else shutil.which('agy')
    if not agy:
        raise RuntimeError('找不到 agy。请先安装并登录 Antigravity CLI。')
    return scan_profile(agy, args)


def legacy_main():
    try:
        return main()
    except (RuntimeError, OSError, ValueError, TypeError, KeyError, subprocess.TimeoutExpired) as error:
        message = str(error) if isinstance(error, RuntimeError) else '检测没能完成，请重试。'
        print(f'\n{message}', file=sys.stderr, flush=True)
        return 1
    except KeyboardInterrupt:
        print('\n已取消检测。', flush=True)
        return 130
