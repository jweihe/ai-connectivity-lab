"""Offline example results used by the desktop and terminal previews."""
from .probes import result

DEMO_CHECKS = ('gemini', 'openai-api', 'agy', 'codex-cli', 'claude-cli')


def demo_events(emit):
    routes = [
        ('Cedar', .34, 'pass', 'pass', 'limited', 'CA'),
        ('Harbor', .59, 'limited', 'pass', 'unknown', 'DE'),
        ('Maple', .48, 'pass', 'unknown', 'blocked', 'GB'),
        ('Summit', .75, 'limited', 'fail', 'unknown', 'NL'),
        ('Willow', .92, None, None, None, None),
        ('Tide', None, None, None, None, None),
    ]
    cli_details = {
        'pass': '模型已回复', 'limited': '后端已连通，当前限流',
        'unknown': '未确认 CLI 回复', 'blocked': '地区不受支持', 'fail': '未收到模型回复',
    }
    emit('start', total=len(routes), checks=DEMO_CHECKS, demo=True)
    for name, seconds, agy, codex, claude, country in routes:
        checks = {
            'gemini': result('pass', '网页与主资源可访问', seconds) if seconds else
            result('fail', '连接未完成'),
            'openai-api': result('pass', 'HTTP 401 · 服务可达，需认证', seconds + .15) if country else
            result('fail', '连接未完成'),
        }
        for ident, state in zip(DEMO_CHECKS[2:], (agy, codex, claude)):
            if state:
                checks[ident] = result(state, cli_details[state], 1.8 if state == 'pass' else None)
        geo = None
        if country:
            geo = {'state': 'pass', 'country': country, 'ip': '203.0.×.×', 'asn': 'AS64496',
                   'signals': ['机房'] if country == 'CA' else ['未命中已查询标记'], 'source': '示例数据',
                   'assessment': 'flagged' if country == 'CA' else 'no_flags', 'checked_flags': 4,
                   'risk_score': 15 if country == 'CA' else 0}
        emit('node', name=name, checks=checks, geo=geo)
    emit('done', tested=len(routes))
