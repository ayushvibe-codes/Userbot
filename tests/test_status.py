"""The .status card: uptime, running actions, and the code-block layout."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from bot.ai import providers
from bot.core import system, ui
import pytest
from bot.commands import owner

pytestmark = pytest.mark.usefixtures('no_delays')


@pytest.fixture(autouse=True)
def no_network_ping(monkeypatch):
    """.status pings Telegram; the tests use a fixed value instead of a real round trip."""
    async def fake_ping():
        return 42.0
    monkeypatch.setattr(owner, 'telegram_ping_ms', fake_ping)


def test_uptime_format():
    from bot.commands import owner
    assert owner.fmt_uptime(30 * 3600 + 40 * 60 + 13) == '30h:40m:13s'
    assert owner.fmt_uptime(59) == '0h:00m:59s'


def test_status_does_not_count_itself_as_running(monkeypatch, fake_client):
    """.status runs through the same wrapper as every command, so it is in RUNNING: it must not count itself."""
    monkeypatch.setattr(providers, 'key_list', lambda: [])
    system.RUNNING.clear()
    ev = _ev()

    async def scenario():
        task = asyncio.ensure_future(system._guarded(owner.status_cmd, ev))
        system.RUNNING.add(task)
        task.add_done_callback(system.RUNNING.discard)
        await task

    asyncio.run(scenario())
    assert 'Running actions : 0' in _sent_text(ev)


def _sent_text(ev):
    return ' '.join(str(c.args[0]) for c in ev.edit.await_args_list if c.args)


def _ev(reply=None):
    return SimpleNamespace(chat_id=-100, out=True, fwd_from=None, raw_text='.cmd', pattern_match=None,
                           edit=AsyncMock(), delete=AsyncMock(), is_private=False, is_group=True,
                           get_reply_message=AsyncMock(return_value=reply))


def test_status_card_reports_uptime_and_running_actions(monkeypatch, fake_client):
    monkeypatch.setattr(providers, 'key_list', lambda: [(1, 'gemini', 'k1', False), (2, 'groq', 'k2', True)])
    monkeypatch.setattr(system, 'STARTED', 0)
    monkeypatch.setattr(owner.psutil, 'cpu_percent', lambda interval: 25.6)
    ev = _ev()
    asyncio.run(owner.status_cmd(ev))
    text = _sent_text(ev)
    assert 'Bot Status' in text and 'Uptime' in text and 'Running actions' in text
    assert 'RAM' in text and 'CPU : 25.6%' in text and 'Disk' in text and 'Telegram API Ping' in text
    assert 'Storage : Local files' in text and 'Log status : ' in text
    assert '1 Gemini' in text and '1 Groq or OpenRouter' in text


def test_status_is_one_code_block(fake_client, monkeypatch):
    shown = []

    async def say(ev, text, *a, **k):
        shown.append(text)
    monkeypatch.setattr(ui, 'say', say)

    async def fake_ping():
        return 42.0
    monkeypatch.setattr(owner, 'telegram_ping_ms', fake_ping)
    asyncio.run(owner.status_cmd(SimpleNamespace()))
    text = shown[0]
    assert text.startswith('<pre>') and text.endswith('</pre>')
    assert text.count('<pre>') == 1 and '<b>' not in text
    assert 'Bot Status' in text and 'Uptime' in text
