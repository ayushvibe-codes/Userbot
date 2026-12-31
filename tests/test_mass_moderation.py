"""Mass moderation: confirmation first, admins and bots are never touched, batches follow the flood mode, and stop works."""
import asyncio
import re
from types import SimpleNamespace

import pytest
from telethon import types

from bot.core import settings, ui
from bot.moderation import mass


class _Chat:
    """A fake group: members with admin, bot and deleted flags, and the actions taken on them."""

    def __init__(self, members, admins=(), banned=(), me=1):
        self.members, self.admins, self.banned, self.me = list(members), set(admins), list(banned), me
        self.bans, self.unbans, self.kicks, self.deleted_ids = [], [], [], []

    async def get_me(self):
        return SimpleNamespace(id=self.me)

    async def iter_participants(self, chat_id, filter=None, limit=None):
        pool = self.members
        if filter is types.ChannelParticipantsAdmins:
            pool = [u for u in self.members if u.id in self.admins]
        elif filter is types.ChannelParticipantsKicked:
            pool = self.banned
        for u in pool:
            yield u

    async def edit_permissions(self, chat_id, user, view_messages=True):
        (self.bans if view_messages is False else self.unbans).append(user.id)

    async def kick_participant(self, chat_id, user):
        self.kicks.append(user.id)

    async def delete_messages(self, chat_id, ids):
        self.deleted_ids += list(ids)


def _user(uid, bot=False, deleted=False):
    return SimpleNamespace(id=uid, bot=bot, deleted=deleted, first_name=f'u{uid}', last_name=None, title=None,
                           username=None)


class _Ev:
    chat_id = -100123
    reply_to_msg_id = None
    is_private = False
    is_group = True

    def __init__(self):
        self.shown = []

    async def edit(self, text, **kwargs):
        self.shown.append(text)

    async def delete(self):
        pass


@pytest.fixture
def chat(fake_client, monkeypatch, no_delays):
    members = [_user(1), _user(2, bot=True), _user(3, deleted=True), _user(4), _user(5), _user(6), _user(7)]
    group = _Chat(members, admins={4}, banned=[_user(8), _user(9)])
    for name in ('iter_participants', 'edit_permissions', 'kick_participant', 'delete_messages', 'get_me'):
        monkeypatch.setattr(fake_client, name, getattr(group, name), raising=False)
    monkeypatch.setattr(mass.pacing, 'members', lambda client, chat_id: _gen(group.members))
    monkeypatch.setattr(mass.ui, 'group_only', _allow)
    monkeypatch.setattr(mass, 'CONFIRM_SECONDS', 30)
    mass.PENDING.clear()
    mass.ACTIVE.clear()
    return group


async def _gen(items):
    for item in items:
        yield item


async def _allow(ev):
    return True


def _all(ev, client):
    return [re.sub(r'<[^>]+>', '', s) for s in ev.shown + [m.text for m in client.sent]]


def _run_cmd(cmd, ev, text, monkeypatch):
    monkeypatch.setattr(ui, 'arg_of', lambda e: text)
    asyncio.run(cmd(ev))


def test_banall_shows_the_count_and_needs_a_yes(chat, fake_client, monkeypatch):
    ev = _Ev()
    _run_cmd(mass.banall_cmd, ev, '', monkeypatch)
    assert chat.bans == []                          # nothing banned yet
    assert any('.banall yes' in s and 'Members to ban · 3' in s for s in _all(ev, fake_client))


def test_banall_bans_every_eligible_member(chat, fake_client, monkeypatch):
    ev = _Ev()
    _run_cmd(mass.banall_cmd, ev, '', monkeypatch)
    _run_cmd(mass.banall_cmd, ev, 'yes', monkeypatch)
    assert sorted(chat.bans) == [5, 6, 7]           # not me, the bot, the deleted account or the admin
    assert any('100%' in s for s in ev.shown)


def test_confirmation_expires(chat, fake_client, monkeypatch):
    ev = _Ev()
    _run_cmd(mass.banall_cmd, ev, '', monkeypatch)
    key = (ev.chat_id, 'banall')
    mass.PENDING[key] = (mass.time.time() - 999, mass.PENDING[key][1])
    _run_cmd(mass.banall_cmd, ev, 'yes', monkeypatch)
    assert chat.bans == []                          # an expired confirmation does nothing


def test_a_count_is_no_longer_accepted(chat, fake_client, monkeypatch):
    ev = _Ev()
    _run_cmd(mass.unbanall_cmd, ev, '10', monkeypatch)
    assert any('shows the count and asks first' in s for s in ev.shown)
    assert (ev.chat_id, 'unbanall') not in mass.PENDING


def test_unbanall_lifts_every_ban(chat, fake_client, monkeypatch):
    ev = _Ev()
    _run_cmd(mass.unbanall_cmd, ev, '', monkeypatch)
    assert chat.unbans == [] and any('Banned users · 2' in s for s in _all(ev, fake_client))
    _run_cmd(mass.unbanall_cmd, ev, 'yes', monkeypatch)
    assert sorted(chat.unbans) == [8, 9]


def test_unbanall_refuses_a_small_group(chat, fake_client, monkeypatch):
    ev = _Ev()
    ev.is_channel = False
    _run_cmd(mass.unbanall_cmd, ev, '', monkeypatch)
    assert not mass.PENDING and any('no ban list' in s for s in ev.shown)


def test_zombies_removes_only_deleted_accounts(chat, fake_client, monkeypatch):
    ev = _Ev()
    _run_cmd(mass.zombies_cmd, ev, '', monkeypatch)
    _run_cmd(mass.zombies_cmd, ev, 'yes', monkeypatch)
    assert chat.kicks == [3]


def test_delall_deletes_every_message_in_batches(fake_client, monkeypatch, no_delays):
    messages = [SimpleNamespace(id=i) for i in range(1, 251)]

    async def iter_messages(chat_id, wait_time=None, **kwargs):
        for m in messages:
            yield m
    deleted = []

    async def delete_messages(chat_id, ids):
        deleted.append(list(ids))
    monkeypatch.setattr(fake_client, 'iter_messages', iter_messages, raising=False)
    monkeypatch.setattr(fake_client, 'delete_messages', delete_messages, raising=False)
    monkeypatch.setattr(mass.ui, 'group_only', _allow)
    mass.PENDING.clear()
    ev = _Ev()
    _run_cmd(mass.delall_cmd, ev, '', monkeypatch)
    _run_cmd(mass.delall_cmd, ev, 'yes', monkeypatch)
    assert sum(len(batch) for batch in deleted) == 250
    assert all(len(batch) <= mass.DELETE_CHUNK for batch in deleted)


def test_safe_mode_waits_longer_between_batches(monkeypatch):
    settings.CONFIG['flwait_mode'] = 'safe'
    try:
        size, pause = mass.batch_plan()
        assert (size, pause) == mass.BATCHES['safe']
    finally:
        settings.CONFIG['flwait_mode'] = 'normal'
    assert mass.batch_plan() == mass.BATCHES['normal']
    assert mass.BATCHES['safe'][1] > mass.BATCHES['normal'][1]


def test_stop_ends_a_run_after_the_current_batch(chat, fake_client, monkeypatch):
    ev = _Ev()
    targets = [_user(100 + i) for i in range(12)]
    pauses = []

    async def fake_sleep(seconds):
        pauses.append(seconds)
        mass.ACTIVE.discard((ev.chat_id, 'banall'))   # .banall stop arrives during the first pause
    monkeypatch.setattr(mass.asyncio, 'sleep', fake_sleep)

    async def ban(user):
        chat.bans.append(user.id)
    asyncio.run(mass._run(ev, 'banall', targets, ban, 'Banning members'))
    assert not any('100%' in s for s in ev.shown)   # a stopped run never claims to be complete
    assert len(chat.bans) == mass.BATCHES['normal'][0]   # only the first batch ran
    assert any('5/12' in s and 'Banned · 5' in s for s in _all(ev, fake_client))   # the run reported how far it got


def test_gives_up_when_nothing_works(chat, fake_client, monkeypatch):
    ev = _Ev()
    targets = [_user(200 + i) for i in range(10)]

    async def refused(user):
        raise PermissionError('not an admin')
    asyncio.run(mass._run(ev, 'banall', targets, refused, 'Banning members'))
    assert any('Nothing succeeded' in s for s in ev.shown)


def test_mass_commands_never_run_for_other_people():
    for cmd in mass.COMMANDS:
        assert cmd.anon is False


def test_bar_format_redraws_on_a_timer_and_is_deleted(monkeypatch):
    from bot.core import progress
    monkeypatch.setattr(progress, 'EVERY', 0.02)
    ev = _Ev()

    async def scenario():
        async with progress.Progress(ev, 'Banning', 4) as bar:
            bar.done = 1
            await asyncio.sleep(0.05)
            bar.done = 4
            await bar.finish('Banall complete')

    asyncio.run(scenario())
    heads, bars = zip(*(s.split('\n') for s in ev.shown))
    assert set(heads) == {'🔨 ʙᴀɴɴɪɴɢ'}
    assert bars[0].split()[1] == '10%' and '25%' in bars[1] and '100%' in bars[-1]
    assert all(line.endswith('0s') for line in bars)


def test_time_taken_is_readable():
    assert ui.elapsed_text(5.9) == '5s' and ui.elapsed_text(65) == '1m 05s'


def test_a_failed_task_never_shows_100_percent(fake_client):
    ev = _Ev()

    async def scenario():
        async def broken():
            raise RuntimeError('no')
        with pytest.raises(RuntimeError):
            await ui.with_progress(ev, 'Thinking', broken())
        await ev.edit('error card')

    asyncio.run(scenario())
    assert ev.shown[-1] == 'error card' and not any('100%' in s for s in ev.shown)
