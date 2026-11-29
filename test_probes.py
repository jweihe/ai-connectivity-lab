import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import probes


class ProbeTests(unittest.TestCase):
    def test_custom_web_probe_and_duplicate_id(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'checks.json'
            spec = {'id': 'example', 'label': '示例', 'url': 'https://example.com/', 'statuses': [200, 401]}
            path.write_text(json.dumps([spec]))
            self.assertEqual(probes.catalog(path)['example']['kind'], 'web')
            path.write_text(json.dumps([spec, spec]))
            with self.assertRaises(ValueError):
                probes.catalog(path)

    def test_custom_url_rejects_credentials_and_query_data(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'checks.json'
            for url in ('http://example.com', 'https://user:pass@example.com', 'https://example.com/?token=fake'):
                path.write_text(json.dumps([{'id': 'example', 'label': 'example', 'url': url}]))
                with self.subTest(url=url), self.assertRaises(ValueError):
                    probes.catalog(path)

    def test_cli_scope_and_rate_limit(self):
        self.assertEqual(probes.cli_state('CHECK', True, 'CHECK', False)[0], 'unknown')
        self.assertEqual(probes.cli_state('HTTP 429', False, 'CHECK', True)[0], 'limited')
        self.assertEqual(probes.cli_state('unsupported_country HTTP 429', False, 'CHECK', True)[0], 'blocked')
        self.assertFalse(probes.backend_host('codex-cli', 'chatgpt.com.example.org'))
        self.assertTrue(probes.backend_host('codex-cli', 'api.openai.com'))

    def test_masked_ip_and_explicit_query_signals(self):
        raw = json.dumps({'ip': '203.0.113.75', 'isp': {'asn': 'AS64500'},
                          'location': {'country_code': 'CA'}, 'risk': {'is_datacenter': True}})
        with patch('probes.scan.curl', return_value=(200, 0.4, (probes.IP_URL, raw))):
            geo = probes.inspect_ip(12345)
        self.assertEqual(geo['signals'], ['机房'])
        self.assertEqual(geo['assessment'], 'flagged')
        self.assertEqual(geo['checked_flags'], 1)
        self.assertEqual(geo['ip'], '203.0.×.×')
        self.assertNotIn('203.0.113.75', json.dumps(geo))
        self.assertEqual(probes.masked_ip('2001:db8:1:2:3:4:5:6'), '2001:0db8:0001:…')

    def test_no_flags_requires_all_classifications(self):
        data = {'ip': '203.0.113.75', 'isp': {}, 'location': {}, 'risk': {'is_proxy': False}}
        with patch('probes.scan.curl', return_value=(200, 0.4, (probes.IP_URL, json.dumps(data)))):
            self.assertEqual(probes.inspect_ip(12345)['assessment'], 'partial')
        data['risk'].update(is_vpn=False, is_tor=False, is_datacenter=False, risk_score=7)
        with patch('probes.scan.curl', return_value=(200, 0.4, (probes.IP_URL, json.dumps(data)))):
            geo = probes.inspect_ip(12345)
        self.assertEqual((geo['assessment'], geo['checked_flags'], geo['risk_score']), ('no_flags', 4, 7))

    def test_cloudflare_fallback_does_not_claim_risk_data(self):
        replies = [(0, 0, ''), (200, 0.5, (probes.TRACE_URL, 'ip=203.0.113.75\nloc=CA\n'))]
        with patch('probes.scan.curl', side_effect=replies):
            geo = probes.inspect_ip(7890)
        self.assertEqual(geo['source'], 'Cloudflare')
        self.assertEqual(geo['assessment'], 'unavailable')
        self.assertEqual(geo['signals'], ['风险标记未取得'])
        self.assertNotIn('203.0.113.75', json.dumps(geo))

    def test_web_never_calls_a_redirect_reachable(self):
        spec = {'url': 'https://example.com/', 'statuses': [200]}
        for status in (200, 403, 429):
            with self.subTest(status=status), patch('probes.scan.curl', return_value=(status, 0.4, 'example.net/')):
                self.assertEqual(probes.web_check('example', spec, 7890, '')['state'], 'fail')

    def test_cli_candidates_rank_by_coverage_then_latency(self):
        full = ('slower', 18080, {'one': probes.result('pass', '', 1), 'two': probes.result('limited', '', 1)})
        fast = ('faster', 18081, {'one': probes.result('pass', '', 0.1)})
        slow = ('slow', 18082, {'one': probes.result('pass', '', 0.5)})
        self.assertEqual(sorted([slow, fast, full], key=probes.candidate_order), [full, fast, slow])

    def test_defaults_do_not_call_signed_in_cli(self):
        self.assertTrue(probes.DEFAULT_CHECKS)
        self.assertTrue(all(probes.SERVICES[key]['kind'] == 'web' for key in probes.DEFAULT_CHECKS))


if __name__ == '__main__':
    unittest.main()
