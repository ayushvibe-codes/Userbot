"""Regressions: results overwritten by the progress bar, silent failures, AFK and key handling."""
import asyncio
from types import SimpleNamespace

from bot.ai import key_commands, providers
from bot.chat import afk
from bot.core import system, ui
from bot.moderation import mass


class Event:
    out, fwd_from, chat_id, id = True, None, -100, 5

    def __init__(self, raw_text='.x', arg=''):
        self.raw_text, self.edits, self.deleted = raw_text, [], False
        self.pattern_match = SimpleNamespace(group=lambda i: arg, re=SimpleNamespace(groups=1))

    async def edit(self, text, **kwargs):
        self.edits.append(text)

    async def delete(self):
        self.deleted = True


def test_progress_bar_does_not_cover_a_result(fake_client, monkeypatch):
    monkeypatch.setattr(ui, 'PROGRESS_EDIT', 0.01)
    ev = Event()

    async def job():
        await ui.say(ev, 'result', 0.05)

    asyncio.run(ui.with_progress(ev, 'Counting', job()))
    assert '100%' in ev.edits[-1] and ev.deleted             # the bar finished and was deleted
    assert [m.text for m in fake_client.sent] == ['result']  # the result is its own message


def test_failed_command_shows_the_error(fake_client, no_delays):
    ev = Event()

    async def broken(_):
        raise RuntimeError('no rights')

    asyncio.run(system.safe(broken)(ev))
    assert 'no rights' in ev.edits[-1]


def test_delall_keeps_its_own_progress_message(fake_client, no_delays):
    deleted = []

    async def messages(chat, **kwargs):
        for i in (5, 4, 3):
            yield SimpleNamespace(id=i)

    async def delete_messages(chat, ids):
        deleted.extend(ids)

    fake_client.iter_messages, fake_client.delete_messages = messages, delete_messages
    asyncio.run(mass._delete_all(Event('.delall yes')))
    assert deleted == [4, 3]


def test_saved_messages_do_not_end_afk(fake_client, monkeypatch):
    monkeypatch.setattr(afk, 'AFK', {'on': True, 'since': 0, 'seen': {}})
    ev = Event('Ghostmode alert')
    ev.chat_id = 1   # the fake account's own id
    asyncio.run(afk.afk_off(ev))
    assert afk.AFK


def test_project_key_can_be_deleted(fake_client, isolated_config, no_delays, monkeypatch):
    monkeypatch.setattr(providers.settings, 'GEMINI_KEYS', '')
    for name in [n for n in providers.os.environ if n.startswith('GEMINI_KEY')]:
        monkeypatch.delenv(name)
    isolated_config.CONFIG['keys'] = {'gemini': ['p1=AIzaTestKey123456']}
    asyncio.run(key_commands.delkey_cmd(Event('.delkey 1', '1')))
    assert isolated_config.CONFIG['keys']['gemini'] == []
