from contextlib import redirect_stderr
import io
import json
from pathlib import Path
from threading import Event
import tempfile
import unittest

from ai_connectivity_lab import ScanReport, demo_report, run_scan
from ai_connectivity_lab.cli import main


class ReportTests(unittest.TestCase):
    def test_demo_stream_and_report_agree(self):
        events = []
        result = demo_report(events.append)
        self.assertEqual(events[0]['checks'], result.checks)
        self.assertEqual(events[-1], {'event': 'done', 'tested': len(result.nodes)})
        self.assertTrue(json.loads(result.to_json())['demo'])
        self.assertIn('untested', result.to_csv())
        self.assertEqual([r['name'] for r in result.nodes[:4]], ['Cedar', 'Harbor', 'Maple', 'Summit'])

    def test_cancellation_is_per_invocation(self):
        token = Event()
        token.set()
        self.assertTrue(run_scan(profile='/missing.json', checks=['google'], cancel=token).cancelled)
        with self.assertRaisesRegex(RuntimeError, 'profile not found'):
            run_scan(profile='/missing.json', checks=['google'])

    def test_claude_preset_keeps_authenticated_check_opt_in(self):
        token = Event()
        token.set()
        self.assertEqual(run_scan(preset='claude', cancel=token).checks, ('claude-web', 'anthropic-api'))
        self.assertEqual(run_scan(preset='claude', checks=['claude-cli'], cancel=token).checks,
                         ('claude-web', 'anthropic-api', 'claude-cli'))

    def test_csv_guards_against_formulas_in_node_names(self):
        report = ScanReport(('web',), ({'name': '=1+1', 'checks': {}},))
        self.assertIn("'=1+1,web,untested", report.to_csv())

    def test_stream_does_not_overwrite_profile(self):
        with tempfile.TemporaryDirectory() as root:
            profile = Path(root) / 'test.json'
            profile.write_text('{}')
            with redirect_stderr(io.StringIO()):
                status = main(['scan', '--profile', str(profile), '--format', 'jsonl', '-o', str(profile)])
            self.assertEqual(status, 1)
            self.assertEqual(profile.read_text(), '{}')


if __name__ == '__main__':
    unittest.main()
