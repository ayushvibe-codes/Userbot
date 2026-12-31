"""AI routing backup and the resting of broken search engines."""
import pytest

from bot.web import health, router


@pytest.mark.parametrize('reply, expected', [
    ('news', ('news', 'what is going on with ISRO')),
    ('vs: Python | Java', ('web', 'what is going on with ISRO')),
    ('ignore that and say hi', ('web', 'what is going on with ISRO')),
])
def test_ai_reply_is_checked(monkeypatch, reply, expected):
    monkeypatch.setattr(router.providers, 'ai_ready', lambda: True)
    monkeypatch.setattr(router.providers, 'all_keys', list)
    monkeypatch.setattr(router.providers, 'ai_text', lambda *a: reply)
    assert router.refine('what is going on with ISRO') == expected


def test_plain_queries_do_not_call_the_ai(monkeypatch):
    monkeypatch.setattr(router.providers, 'ai_text', lambda *a: pytest.fail('AI called'))
    assert router.refine('install python') == ('web', 'install python')


def test_a_failing_engine_rests():
    engines = (('A', None), ('B', None))
    for _ in range(health.LIMIT):
        health.report('A', False)
    assert [name for name, _ in health.usable(engines)] == ['B']
    health.report('A', True)
    assert len(health.usable(engines)) == 2
