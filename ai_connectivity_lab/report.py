"""Collect the streamed scanner output into a report for Python callers."""
import argparse
import csv
from dataclasses import asdict, dataclass
import io
import json
from pathlib import Path
from threading import Event
from typing import Callable, Iterable, Optional

from . import probes
from .demo import demo_events

EventHandler = Callable[[dict], None]


@dataclass(frozen=True)
class ScanReport:
    checks: tuple
    nodes: tuple
    cancelled: bool = False
    demo: bool = False

    def as_dict(self):
        return asdict(self)

    def to_json(self):
        return json.dumps(self.as_dict(), ensure_ascii=False, indent=2)

    def to_csv(self):
        output = io.StringIO(newline='')
        writer = csv.writer(output)
        writer.writerow(('node', 'check', 'state', 'seconds', 'detail', 'country', 'masked_ip',
                         'risk_assessment', 'checked_flags', 'risk_score'))
        for row in self.nodes:
            geo = row.get('geo') or {}
            for check in self.checks:
                observation = row['checks'].get(check, {})
                values = (row['name'], check, observation.get('state', 'untested'),
                          observation.get('seconds'), observation.get('detail'),
                          geo.get('country'), geo.get('ip'), geo.get('assessment'),
                          geo.get('checked_flags'), geo.get('risk_score'))
                # Names and custom fields may come from untrusted subscription files.
                writer.writerow("'" + v if isinstance(v, str) and
                                v.lstrip().startswith(('=', '+', '-', '@', '\t', '\r', '\n'))
                                else v for v in values)
        return output.getvalue()


def _collect(produce, on_event=None):
    checks = ()
    nodes = {}
    demo = False

    def collect(event, **fields):
        nonlocal checks, demo
        if event == 'start':
            checks = tuple(fields['checks'])
            demo = fields.get('demo', False)
        if event == 'node':
            nodes[fields['name']] = fields
        if on_event is not None:
            on_event({'event': event, **fields})

    status = produce(collect)
    ranked = sorted(nodes.values(), key=lambda row: probes.candidate_order(
        (row['name'], None, row['checks'])))
    return ScanReport(checks, tuple(ranked), cancelled=status == 130, demo=demo)


def demo_report(on_event: Optional[EventHandler] = None) -> ScanReport:
    """Return an example report without reading local configuration or using the network."""
    return _collect(demo_events, on_event)


def run_scan(*, profile=None, core=None, group=None, nodes: Iterable[str] = (),
             checks: Iterable[str] = (), limit: int = 6, ip: bool = False,
             catalog_file=None, model=None, preset=None, query='connection test',
             on_event: Optional[EventHandler] = None,
             cancel: Optional[Event] = None) -> ScanReport:
    """Run probes on a temporary Mihomo instance and return a ranked report."""
    if type(limit) is not int or not 1 <= limit <= 12:
        raise ValueError('limit must be an integer between 1 and 12')
    if isinstance(nodes, str) or isinstance(checks, str):
        raise TypeError('nodes and checks must be iterables of identifiers, not strings')
    services = probes.catalog(Path(catalog_file).expanduser() if catalog_file is not None else None)
    args = argparse.Namespace(
        profile=Path(profile if profile is not None else probes.scan.default_profile()).expanduser().resolve(),
        core=Path(core if core is not None else probes.default_core()).expanduser().resolve(),
        group=group, node=tuple(nodes), check=tuple(checks), limit=limit, ip=ip,
        model=model, preset=preset, query=query,
    )
    return _collect(lambda emit: probes.run(args, services, emit=emit, cancel=cancel), on_event)
