import json
from pathlib import Path
import unittest

from scan import agy_outcome, priority, select_proxies


class AgyOutcomeTests(unittest.TestCase):
    def test_model_reply_requires_observed_route(self):
        self.assertEqual(agy_outcome(0, 'AGY_OK\n', 'AGY_OK', True), (True, 'agy 已回复'))
        self.assertFalse(agy_outcome(0, 'AGY_OK\n', 'AGY_OK', False)[0])

    def test_rate_limit_requires_observed_route(self):
        response = 'RESOURCE_EXHAUSTED (code 429): Individual quota reached'
        self.assertTrue(agy_outcome(1, response, 'AGY_OK', True)[0])
        self.assertFalse(agy_outcome(1, response, 'AGY_OK', False)[0])

    def test_region_error_takes_precedence_over_rate_limit(self):
        response = 'User location is not supported for the API use. HTTP 429'
        self.assertEqual(agy_outcome(1, response, 'AGY_OK', True), (False, '地区不受支持'))

    def test_login_and_timeout_fail(self):
        for response in ('login required', 'request timed out'):
            with self.subTest(response=response):
                self.assertFalse(agy_outcome(1, response, 'AGY_OK', True)[0])


class ProxySelectionTests(unittest.TestCase):
    def test_recommendation_uses_latency(self):
        candidates = [('fast', 18080, 0.15, 0.25), ('slow', 18081, 0.1, 0.5)]
        self.assertEqual(sorted(reversed(candidates), key=priority), candidates)

    def test_nested_groups_ignore_cycles_and_builtin_policies(self):
        profile = {
            'proxies': [{'name': '节点 A'}],
            'proxy-groups': [
                {'name': '主组', 'proxies': ['备选', 'DIRECT']},
                {'name': '备选', 'proxies': ['主组', '节点 A']},
            ],
        }
        self.assertEqual(select_proxies(profile, '主组'), [{'name': '节点 A'}])

    def test_provider_only_profile_names_the_dependency(self):
        with self.assertRaisesRegex(RuntimeError, '内联 proxies'):
            select_proxies({'proxy-providers': {'example': {}}}, None)


class ProxyBridgeProfileTests(unittest.TestCase):
    def test_profile_has_only_two_targeted_rules(self):
        path = Path(__file__).parent / 'profiles/gemini-antigravity.pbprofile'
        profile = json.loads(path.read_text(encoding='utf-8'))
        self.assertFalse(profile['dnsEnabled'])
        self.assertFalse(profile['runAtStartup'])
        rules = profile['proxyRules']
        self.assertEqual([r['processNames'] for r in rules], [
            'com.google.GeminiMacOS',
            'com.google.antigravity; /Applications/Antigravity.app/*',
        ])
        for rule in rules:
            self.assertEqual(rule['targetPorts'], '443')
            self.assertEqual(rule['protocol'], 'TCP')
            self.assertEqual(rule['action'], profile['proxyConfigs'][0]['id'])


if __name__ == '__main__':
    unittest.main()
