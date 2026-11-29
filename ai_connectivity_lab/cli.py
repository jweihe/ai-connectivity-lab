"""Command line interface for interactive and scripted scans."""
import argparse
from contextlib import nullcontext
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from threading import Event
from unicodedata import east_asian_width

from . import demo_report, probes, run_scan

SYMBOLS = {'pass': 'OK', 'limited': 'LIM', 'blocked': 'BLK', 'fail': 'FAIL', 'unknown': '?'}


def _width(text):
    return sum(2 if east_asian_width(char) in ('W', 'F') else 1 for char in text)


def _safe(value):
    # Subscription labels may contain terminal control sequences.
    return ''.join(char if char.isprintable() else ' ' for char in str(value))


def table(rows):
    rows = [tuple(_safe(value) for value in row) for row in rows]
    widths = [max(_width(value) for value in column) for column in zip(*rows)]

    def line(row):
        return '  '.join(value + ' ' * (width - _width(value))
                         for value, width in zip(row, widths)).rstrip()

    divider = tuple('-' * width for width in widths)
    return '\n'.join(line(row) for row in [rows[0], divider, *rows[1:]])


def _show(report):
    has_exit = any(row.get('geo') is not None for row in report.nodes)
    risk_labels = {'flagged': 'Flagged', 'no_flags': 'No match',
                   'partial': 'Incomplete', 'unavailable': 'Unavailable'}
    risk_column = ('IP flags',) if has_exit else ()
    rows = [('Route', 'Reachable', 'Web/API', 'Exit', *risk_column, *report.checks)]
    for node in report.nodes:
        checks = node['checks']
        passed = sum(observation['state'] in probes.PASS for observation in checks.values())
        seconds = probes.web_latency(checks)
        latency = f'{seconds * 1000:.0f} ms' if seconds is not None else '-'
        geo = node.get('geo') or {}
        states = [SYMBOLS.get(checks.get(key, {}).get('state'), '-') for key in report.checks]
        risk = risk_labels.get(geo.get('assessment'), '-')
        if geo.get('risk_score') is not None:
            risk += f" {geo['risk_score']}/100"
        exit_columns = (geo.get('country') or '-', *((risk,) if has_exit else ()))
        rows.append((node['name'], f'{passed}/{len(report.checks)}', latency, *exit_columns, *states))
    legend = 'OK reachable  LIM rate-limited  BLK blocked  FAIL failed  ? unconfirmed  - untested'
    title = 'Offline demo' if report.demo else 'Scan cancelled (partial)' if report.cancelled else 'Scan complete'
    return '\n\n'.join((f'{title} · {len(report.nodes)} routes', table(rows), legend))


def _doctor(args):
    profile = (args.profile or probes.scan.default_profile()).expanduser()
    core = (args.core or probes.default_core()).expanduser()
    rows = [('Requirement', 'Status', 'Details')]
    valid = all((bool(shutil.which('curl')), core.is_file() and os.access(core, os.X_OK), profile.is_file()))
    for label, path, available in [('curl', shutil.which('curl'), bool(shutil.which('curl'))),
                                   ('Mihomo', core, core.is_file() and os.access(core, os.X_OK)),
                                   ('Profile', profile, profile.is_file())]:
        rows.append((label, 'Ready' if available else 'Missing', path or '-'))
    if profile.is_file():
        try:
            config = probes.scan.read_profile(profile)
            count = len(probes.scan.select_proxies(config, None))
        except (OSError, ValueError, RuntimeError, TypeError, KeyError, subprocess.TimeoutExpired) as error:
            rows.append(('Profile nodes', 'Failed', str(error) if isinstance(error, RuntimeError)
                         else 'Unable to read configuration'))
            valid = False
        else:
            rows.append(('Profile nodes', 'Ready' if count else 'Missing', f'{count} testable routes'))
            valid = valid and count > 0
    for binary in ('agy', 'codex', 'claude'):
        path = probes.executable(binary)
        rows.append((binary, 'Installed' if path else 'Optional', path or '-'))
    print(table(rows))
    return 0 if valid else 1


def _run(args):
    if args.output and args.command == 'scan':
        inputs = [args.profile or probes.scan.default_profile(), args.core or probes.default_core(), args.catalog_file]
        output = args.output.expanduser().resolve()
        if any(p is not None and p.expanduser().resolve() == output for p in inputs):
            raise ValueError('The report output must differ from the input files and executable.')
    cancel = Event()
    previous = {sig: signal.signal(sig, lambda *_: cancel.set()) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        if args.format == 'jsonl':
            context = args.output.open('w', encoding='utf-8') if args.output else nullcontext(sys.stdout)
        else:
            context = nullcontext(None)
        with context as stream:
            def on_event(event):
                if stream is not None:
                    print(json.dumps(event, ensure_ascii=False), file=stream, flush=True)
                elif sys.stderr.isatty() and event['event'] == 'progress':
                    print(f"\r{event['phase']}: {event['count']}/{event['total']}  ", end='', file=sys.stderr, flush=True)

            if args.command == 'demo':
                report = demo_report(on_event)
            else:
                report = run_scan(profile=args.profile, core=args.core, group=args.group,
                                  nodes=args.node, checks=args.check, limit=args.limit, ip=args.ip,
                                  catalog_file=args.catalog_file, model=args.model, preset=args.preset, on_event=on_event,
                                  cancel=cancel)

        if args.format != 'jsonl':
            if sys.stderr.isatty() and args.command == 'scan':
                print(file=sys.stderr)
            content = {'table': lambda: _show(report), 'json': report.to_json, 'csv': report.to_csv}[args.format]()
            if args.output:
                args.output.write_text(content, encoding='utf-8')
            else:
                print(content, end='' if content.endswith('\n') else '\n')
        return 130 if report.cancelled else 0
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def main(argv=None):
    parser = argparse.ArgumentParser(prog='ai-connectivity', description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    scan = commands.add_parser('scan', help='Test routes using a local Mihomo profile')
    doctor = commands.add_parser('doctor', help='Check configuration and local dependencies')
    for command in (scan, doctor):
        command.add_argument('--profile', type=Path, help='Mihomo YAML or JSON configuration file')
        command.add_argument('--core', type=Path, help='Path to a Mihomo executable')
    scan.add_argument('--group', help='Test a single policy group')
    scan.add_argument('--node', action='append', default=[], help='Match an exact node name; repeatable')
    scan.add_argument('--check', action='append', default=[], help='Check ID; repeatable')
    scan.add_argument('--limit', type=int, choices=range(1, 13), default=6,
                      help='Maximum candidates for CLI and exit checks (default: 6)')
    scan.add_argument('--ip', action='store_true', help='Look up exit metadata; addresses are masked')
    scan.add_argument('--preset', choices=probes.PRESETS,
                      help='Apply service checks before any additional --check selections')
    scan.add_argument('--model', help='Model ID for Antigravity CLI')
    catalog = commands.add_parser('checks', help='List available checks')
    for command in (scan, catalog):
        command.add_argument('--catalog-file', type=Path, help='JSON file of additional HTTPS checks')
    demo = commands.add_parser('demo', help='Show an offline example report')
    for command in (scan, demo):
        command.add_argument('--format', choices=('table', 'json', 'jsonl', 'csv'), default='table')
        command.add_argument('-o', '--output', type=Path, help='Write the report to a file')
    args = parser.parse_args(argv)
    if getattr(args, 'output', None):
        args.output = args.output.expanduser()
    try:
        if args.command == 'doctor':
            return _doctor(args)
        if args.command == 'checks':
            services = probes.catalog(args.catalog_file.expanduser() if args.catalog_file else None)
            print(table([('ID', 'Kind', 'Default', 'Name'),
                         *((spec['id'], spec['kind'], 'yes' if spec['enabled_by_default'] else '-', spec['label'])
                           for spec in probes.catalog_event(services))]))
            return 0
        return _run(args)
    except (OSError, ValueError, RuntimeError, TypeError, KeyError, subprocess.TimeoutExpired) as error:
        message = str(error) if isinstance(error, (ValueError, RuntimeError)) else 'Unable to read configuration or complete the scan.'
        print(_safe(message), file=sys.stderr)
        return 1
