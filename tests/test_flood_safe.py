"""Safe mode (.flwait safe): scans pace their pages, flood waits are reported with the seconds, and the
normal modes keep the bot's usual behaviour."""
import asyncio
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telethon.errors import FloodWaitError

from bot.chat import admin
from bot.charts import profile
from bot.core import pacing, system, ui

pytestmark = pytest.mark.usefixtures('no_delays')


def _flood(seconds):
    err = FloodWaitError(request=None, capture=0)
    err.seconds = seconds
    return err


def _ev(text, reply=None, name='flwait'):
    """An event shaped like the registry's: the arguments are the first capture group."""
    body = r'\s+'.join(re.escape(word) for word in name.split())
    match = re.match(rf'(?is)^\.{body}(?:\s+(.*))?$', text)
    return SimpleNamespace(chat_id=-100, out=True, raw_text=text, pattern_match=match, is_private=False,
                           is_group=True, fwd_from=None, edit=AsyncMock(), delete=AsyncMock(), reply_to_msg_id=None,
                           get_reply_message=AsyncMock(return_value=reply))


def _shown(ev):
    bar = getattr(ev, '_bar', None)
    edit = bar.edit_command if isinstance(bar, ui.Bar) else ev.edit   # the progress bar takes over ev.edit
    posted = [m.text for m in ui.state.client.sent]                    # results after a bar are new messages
    return ' '.join([str(c.args[0]) for c in edit.await_args_list if c.args] + posted)


# ---------- modes ----------

def test_default_mode_is_normal_and_scans_are_not_paced(isolated_config):
    assert pacing.mode() == 'normal' and not pacing.is_safe()
    assert pacing.scan_wait() is None


def test_only_safe_turns_scan_pacing_on(isolated_config):
    for name in ('fast', 'normal', 'off', 'custom'):
        isolated_config.CONFIG['flwait_mode'] = name
        assert not pacing.is_safe() and pacing.scan_wait() is None, name
    isolated_config.CONFIG['flwait_mode'] = 'safe'
    assert pacing.is_safe() and pacing.scan_wait() == pacing.SCAN_PAUSE_SAFE


def test_unknown_mode_counts_as_normal(isolated_config):
    isolated_config.CONFIG['flwait_mode'] = 'turbo'
    assert pacing.mode() == 'normal' and not pacing.is_safe()


def test_flwait_safe_sets_the_gap_and_the_mode(fake_client, isolated_config):
    asyncio.run(admin.flwait_cmd(_ev('.flwait safe', )))
    assert isolated_config.CONFIG['flwait'] == 3 and isolated_config.CONFIG['flwait_mode'] == 'safe'


def test_flwait_number_is_custom_not_safe(fake_client, isolated_config):
    asyncio.run(admin.flwait_cmd(_ev('.flwait 4')))
    assert isolated_config.CONFIG['flwait'] == 4 and isolated_config.CONFIG['flwait_mode'] == 'custom'
    assert not pacing.is_safe()


def test_flwait_normal_turns_safe_off(fake_client, isolated_config):
    isolated_config.CONFIG['flwait_mode'] = 'safe'
    asyncio.run(admin.flwait_cmd(_ev('.flwait normal')))
    assert isolated_config.CONFIG['flwait_mode'] == 'normal' and not pacing.is_safe()


def test_flwait_card_explains_safe_and_normal(fake_client, isolated_config):
    isolated_config.CONFIG['flwait_mode'] = 'normal'
    normal = admin.flwait_card()
    assert 'Scans run at full speed' in normal and 'Between scan pages' not in normal
    isolated_config.CONFIG['flwait_mode'] = 'safe'
    isolated_config.CONFIG['flwait'] = 3
    safe = admin.flwait_card()
    assert 'Between scan pages: 1s' in safe and 'Flood waits' in safe and 'Mode:' in safe


def test_flwait_bad_value_shows_usage(fake_client, isolated_config):
    ev = _ev('.flwait soon')
    asyncio.run(admin.flwait_cmd(ev))
    assert 'safe also paces scans' in _shown(ev)
    assert 'flwait' not in isolated_config.CONFIG


# ---------- flood waits ----------

def test_flood_wait_is_reported_with_the_seconds_in_safe_mode(fake_client, isolated_config):
    isolated_config.CONFIG['flwait_mode'] = 'safe'

    async def handler(ev):
        raise _flood(42)
    ev = _ev('.active 500', name='active')
    asyncio.run(system._guarded(handler, ev))
    assert 'Telegram asked to wait 42 seconds, try again after that' in _shown(ev)


def test_flood_wait_keeps_the_generic_error_outside_safe_mode(fake_client, monkeypatch):
    logged = []
    monkeypatch.setattr(system.log, 'error', lambda *a, **k: logged.append(a))

    async def handler(ev):
        raise _flood(42)
    ev = _ev('.active 500', name='active')
    asyncio.run(system._guarded(handler, ev))
    assert logged and ev.edit.await_count == 0   # no flood reply, the usual error log


def test_other_errors_still_log_in_safe_mode(fake_client, isolated_config, monkeypatch):
    isolated_config.CONFIG['flwait_mode'] = 'safe'
    logged = []
    monkeypatch.setattr(system.log, 'error', lambda *a, **k: logged.append(a))

    async def handler(ev):
        raise ValueError('boom')
    asyncio.run(system._guarded(handler, _ev('.x')))
    assert logged


def test_a_real_scan_reports_its_flood_wait(fake_client, isolated_config, monkeypatch):
    isolated_config.CONFIG['flwait_mode'] = 'safe'
    user = SimpleNamespace(id=5, bot=False, first_name='Ana', last_name=None, username=None)

    async def flooded(*a, **k):
        raise _flood(90)
        yield  # pragma: no cover
    fake_client.iter_messages = flooded
    ev = _ev('.c details 500', reply=SimpleNamespace(sender_id=5, get_sender=AsyncMock(return_value=user)), name='c details')
    asyncio.run(system._guarded(profile.cdetails_cmd, ev))
    assert 'Telegram asked to wait 90 seconds, try again after that' in _shown(ev)


# ---------- pacing of scans ----------

def test_safe_scan_passes_wait_time_to_telegram(fake_client, isolated_config, monkeypatch):
    isolated_config.CONFIG['flwait_mode'] = 'safe'
    seen = []

    async def history(chat_id, limit=None, from_user=None, wait_time=None, **kwargs):
        seen.append(wait_time)
        return
        yield  # pragma: no cover
    fake_client.iter_messages = history
    user = SimpleNamespace(id=5, bot=False, first_name='Ana', last_name=None, username=None)
    ev = _ev('.c details 500', reply=SimpleNamespace(sender_id=5, get_sender=AsyncMock(return_value=user)), name='c details')
    asyncio.run(profile.cdetails_cmd(ev))
    assert seen == [pacing.SCAN_PAUSE_SAFE]


def test_normal_scan_passes_no_wait_time(fake_client, isolated_config):
    seen = []

    async def history(chat_id, limit=None, from_user=None, wait_time=None, **kwargs):
        seen.append(wait_time)
        return
        yield  # pragma: no cover
    fake_client.iter_messages = history
    user = SimpleNamespace(id=5, bot=False, first_name='Ana', last_name=None, username=None)
    ev = _ev('.c details 500', reply=SimpleNamespace(sender_id=5, get_sender=AsyncMock(return_value=user)), name='c details')
    asyncio.run(profile.cdetails_cmd(ev))
    assert seen == [None]


def test_members_pause_between_pages_only_in_safe_mode(isolated_config, monkeypatch):
    pauses = []

    async def fake_sleep(seconds):
        pauses.append(seconds)
    monkeypatch.setattr(pacing.asyncio, 'sleep', fake_sleep)

    class Client:
        def iter_participants(self, chat_id):
            async def gen():
                for i in range(pacing.MEMBER_PAGE * 2 + 5):
                    yield i
            return gen()

    async def collect():
        return [u async for u in pacing.members(Client(), -100)]

    isolated_config.CONFIG['flwait_mode'] = 'normal'
    assert len(asyncio.run(collect())) == pacing.MEMBER_PAGE * 2 + 5 and pauses == []
    isolated_config.CONFIG['flwait_mode'] = 'safe'
    asyncio.run(collect())
    assert pauses == [pacing.SCAN_PAUSE_SAFE, pacing.SCAN_PAUSE_SAFE]   # after each full page of 200
