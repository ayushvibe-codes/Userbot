"""Key management: .gemini removed, .key status, .key DM with image sources, .setkey primary key with fallback,
.addsource for image source keys, and the Groq / OpenRouter environment loader."""
import asyncio
import os
import re
import pathlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

import q
from bot.ai import key_commands
from bot.ai import assistant, providers
from bot.ai.quota import DEAD, QuotaError
from bot.commands import registry
from bot.core import botlog, settings

pytestmark = pytest.mark.usefixtures('no_delays')   # ui.say waits before it removes a card: skip those waits

ROOT = pathlib.Path(__file__).resolve().parents[1]
GROQ_1 = 'gsk_' + 'a' * 30
GROQ_2 = 'gsk_' + 'b' * 30
GEMINI_1 = 'AIza' + 'C' * 35
OPENROUTER_1 = 'sk-or-v1-' + 'd' * 30


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """No real keys leak in from the machine running the tests, and the rejected-key list starts empty."""
    for name in list(os.environ):
        if name in ('GEMINI_KEYS', 'PIXABAY_API_KEY') or re.match(r'(GEMINI_KEY|GROQ_API_KEY|OPENROUTER_API_KEY)(_\d+)?$', name):
            monkeypatch.delenv(name, raising=False)
    DEAD.clear()
    yield
    DEAD.clear()


def _ev(arg='', name='cmd'):
    text = f'.{name} {arg}'.rstrip()
    match = re.match(r'(?is)^\.\w+(?:\s+(.*))?$', text)
    return SimpleNamespace(chat_id=1, out=True, raw_text=text, pattern_match=match, is_group=False,
                           is_private=True, fwd_from=None, edit=AsyncMock(), delete=AsyncMock(),
                           get_reply_message=AsyncMock(return_value=None))


def _shown(ev):
    return ' '.join(str(c.args[0]) for c in ev.edit.await_args_list if c.args)


def _to_me(fake_client):
    return [m.text for m in fake_client.sent if m.chat == 'me']


def _set_keys(**keys):
    settings.CONFIG['keys'] = keys


# ---------- .gemini is gone, the Gemini provider is not ----------

def test_gemini_command_is_removed():
    assert registry.find('gemini') is None
    assert not hasattr(assistant, 'gemini_cmd')


def test_gemini_command_is_not_in_readme():
    readme = (ROOT / 'README.md').read_text()
    assert '| `.gemini`' not in readme and 'Send `.gemini`' not in readme


def test_gemini_provider_still_works_through_key_status():
    assert providers.gemini.__name__ == 'gemini'
    assert registry.find('key') is not None and registry.find('key').names == ('key',)


# ---------- .key status ----------


def test_key_status_never_prints_full_keys(monkeypatch, fake_client):
    monkeypatch.setenv('GEMINI_KEY_1', GEMINI_1)
    _set_keys(groq=[GROQ_1])
    ev = _ev('', 'key')
    asyncio.run(assistant.key_status_cmd(ev))
    text = _shown(ev)
    assert GEMINI_1 not in text and GROQ_1 not in text
    assert GEMINI_1[:4] in text and GROQ_1[-4:] in text   # the masked form is shown


def test_key_status_marks_primary_and_rejected(monkeypatch, fake_client):
    _set_keys(groq=[GROQ_1, GROQ_2])
    settings.CONFIG['primary'] = GROQ_2
    DEAD.add(providers.tag(GROQ_1))   # not a Gemini key, but tag() is what marks a rejected key
    lines = assistant.key_status_lines()
    assert any('Primary key  #2 Groq' in line for line in lines)
    assert any(line.strip().endswith('primary') and '2  Groq' in line for line in lines)


def test_key_status_is_wired_to_the_status_subcommand(monkeypatch, fake_client):
    calls = []

    async def fake_status(ev):
        calls.append(True)
    monkeypatch.setattr(key_commands, 'key_status_cmd', fake_status)
    asyncio.run(assistant.key_cmd(_ev('status', 'key')))
    asyncio.run(assistant.key_cmd(_ev('stats', 'key')))
    assert len(calls) == 2


# ---------- .key DM output ----------


def test_key_with_no_keys_at_all_says_so(fake_client):
    ev = _ev('', 'key')
    asyncio.run(assistant.key_cmd(ev))
    assert 'Add one with' in _shown(ev) and _to_me(fake_client) == []


# ---------- .setkey ----------

def test_setkey_by_serial_sets_primary(fake_client):
    _set_keys(groq=[GROQ_1, GROQ_2])
    ev = _ev('2', 'setkey')
    asyncio.run(assistant.setkey_cmd(ev))
    assert settings.CONFIG['primary'] == GROQ_2
    assert 'Tried first from now on' in _shown(ev) and 'serial 2' in _shown(ev)


def test_setkey_by_provider_name_takes_the_first_key(fake_client):
    _set_keys(groq=[GROQ_1, GROQ_2])
    asyncio.run(assistant.setkey_cmd(_ev('Groq', 'setkey')))
    assert settings.CONFIG['primary'] == GROQ_1


def test_setkey_unknown_serial_and_missing_provider_are_refused(fake_client):
    _set_keys(groq=[GROQ_1])
    ev = _ev('9', 'setkey')
    asyncio.run(assistant.setkey_cmd(ev))
    assert 'No key with serial number 9' in _shown(ev) and 'primary' not in settings.CONFIG
    ev = _ev('openrouter', 'setkey')
    asyncio.run(assistant.setkey_cmd(ev))
    assert 'No openrouter key is set' in _shown(ev) and 'primary' not in settings.CONFIG


def test_setkey_full_key_is_saved_deleted_from_chat_and_made_primary(fake_client):
    ev = _ev(GROQ_2, 'setkey')
    asyncio.run(assistant.setkey_cmd(ev))
    ev.delete.assert_awaited()                       # the key must not stay in the chat
    assert GROQ_2 in settings.CONFIG['keys']['groq']
    assert settings.CONFIG['primary'] == GROQ_2
    assert GROQ_2 not in _shown(ev)
    assert all(GROQ_2 not in t for t in _to_me(fake_client))   # the confirmation shows only the masked key


def test_setkey_full_key_with_unknown_prefix_is_refused_and_deleted(fake_client):
    ev = _ev('notakeyformat123', 'setkey')
    asyncio.run(assistant.setkey_cmd(ev))
    ev.delete.assert_awaited()
    assert 'primary' not in settings.CONFIG
    assert any('Name the provider first' in t for t in _to_me(fake_client))


def test_setkey_off_clears_the_primary(fake_client):
    settings.CONFIG['primary'] = GROQ_1
    asyncio.run(assistant.setkey_cmd(_ev('off', 'setkey')))
    assert 'primary' not in settings.CONFIG


def test_setkey_and_addsource_never_run_for_other_people(fake_client):
    q.register(fake_client)
    incoming = [event for _, event in fake_client.handlers if getattr(event, 'incoming', False)]
    for text in ('.setkey 1', '.addsource pixabay x'):
        assert not any(e.pattern and e.pattern(text) for e in incoming), text


def test_stale_primary_is_ignored_once_its_key_is_gone():
    settings.CONFIG['keys'] = {}
    settings.CONFIG['primary'] = GROQ_1
    assert providers.primary_entry() is None


def test_delkey_clears_the_primary_when_it_removes_that_key(fake_client):
    _set_keys(groq=[GROQ_1, GROQ_2])
    settings.CONFIG['primary'] = GROQ_1
    ev = _ev('1', 'delkey')
    asyncio.run(assistant.delkey_cmd(ev))
    assert 'primary' not in settings.CONFIG
    assert settings.CONFIG['keys']['groq'] == [GROQ_2]
    assert 'primary is cleared' in _shown(ev)


# ---------- primary key runs first, then normal rotation ----------

def test_primary_key_is_tried_first(monkeypatch):
    _set_keys(groq=[GROQ_1, GROQ_2])
    settings.CONFIG['primary'] = GROQ_2
    tried = []

    def fake_chat(provider, key, *a, **k):
        tried.append(key)
        return 'answer'
    monkeypatch.setattr(providers, 'chat_completion', fake_chat)
    monkeypatch.setattr(providers, 'gemini', lambda *a, **k: pytest.fail('Gemini must not run first'))
    assert providers.ai_text('sys', 'hi', []) == 'answer'
    assert tried == [GROQ_2]


def test_failed_primary_falls_back_to_normal_rotation_without_retrying_it(monkeypatch):
    _set_keys(groq=[GROQ_1, GROQ_2])
    settings.CONFIG['primary'] = GROQ_1
    tried = []

    def fake_chat(provider, key, *a, **k):
        tried.append(key)
        if key == GROQ_1:
            raise OSError('timed out')
        return 'fallback answer'
    monkeypatch.setattr(providers, 'chat_completion', fake_chat)
    assert providers.ai_text('sys', 'hi', []) == 'fallback answer'
    assert tried == [GROQ_1, GROQ_2]              # the failed primary is not tried a second time


def test_failed_gemini_primary_is_skipped_by_the_gemini_rotation(monkeypatch):
    monkeypatch.setenv('GEMINI_KEY_1', GEMINI_1)
    monkeypatch.setenv('GEMINI_KEY_2', 'AIza' + 'E' * 35)
    settings.CONFIG['primary'] = GEMINI_1
    seen = []

    def fake_gemini(system, content, keys, *a, **k):
        seen.append([key for key, _ in keys])
        if keys[0][0] == GEMINI_1:
            raise QuotaError('quota used up')
        return 'from the rest'
    monkeypatch.setattr(providers, 'gemini', fake_gemini)
    assert providers.ai_text('sys', 'hi', providers.all_keys()) == 'from the rest'
    assert seen[-1] == ['AIza' + 'E' * 35]         # the rotation no longer offers the failed primary


def test_primary_gemini_key_does_not_wait_for_quota(monkeypatch):
    monkeypatch.setenv('GEMINI_KEY_1', GEMINI_1)
    settings.CONFIG['primary'] = GEMINI_1
    flags = []

    def fake_gemini(system, content, keys, models=None, max_out=None, fast=False, media=(), patient=True):
        flags.append(patient)
        raise QuotaError('busy')
    monkeypatch.setattr(providers, 'gemini', fake_gemini)
    with pytest.raises(QuotaError):
        providers.ai_text('sys', 'hi', providers.all_keys(), [settings.MODELS[0]])
    assert flags and flags[0] is False


def test_primary_gemini_key_moves_to_the_front_for_text_to_speech(monkeypatch):
    monkeypatch.setenv('GEMINI_KEY_1', GEMINI_1)
    monkeypatch.setenv('GEMINI_KEY_2', 'AIza' + 'E' * 35)
    settings.CONFIG['primary'] = 'AIza' + 'E' * 35
    ordered = providers.primary_first(providers.all_keys())
    assert ordered[0][0] == 'AIza' + 'E' * 35


def test_no_primary_leaves_the_order_unchanged(monkeypatch):
    monkeypatch.setenv('GEMINI_KEY_1', GEMINI_1)
    monkeypatch.setenv('GEMINI_KEY_2', 'AIza' + 'E' * 35)
    keys = providers.all_keys()
    assert providers.primary_first(keys) == keys


# ---------- .addsource ----------


# ---------- logging never shows a saved source key ----------

def test_saved_source_keys_are_redacted_from_logs():
    settings.CONFIG['sources'] = {'pixabay': 'zz-pixabay-secret-000111'}
    assert 'zz-pixabay-secret-000111' not in botlog.redact('error with zz-pixabay-secret-000111 inside')


def test_primary_key_is_redacted_from_logs():
    settings.CONFIG['primary'] = 'zz-primary-secret-222333'
    assert 'zz-primary-secret-222333' not in botlog.redact('failed zz-primary-secret-222333 here')


# ---------- Groq and OpenRouter on Render (environment loader) ----------

def test_groq_and_openrouter_keys_load_from_environment(monkeypatch):
    monkeypatch.setenv('GROQ_API_KEY', f'{GROQ_1}, {GROQ_2}')
    monkeypatch.setenv('OPENROUTER_API_KEY', OPENROUTER_1)
    assert providers.other_keys() == [('groq', GROQ_1), ('groq', GROQ_2), ('openrouter', OPENROUTER_1)]
    assert providers.ai_ready()
    assert [p for _, p, _, _ in providers.key_list()] == ['groq', 'groq', 'openrouter']


def test_blank_render_variables_are_ignored(monkeypatch):
    monkeypatch.setenv('GROQ_API_KEY', '')
    monkeypatch.setenv('OPENROUTER_API_KEY', '  ')
    assert providers.other_keys() == []
    assert not providers.ai_ready()


# ---------- commands listed in the help ----------


def test_every_numbered_groq_and_openrouter_key_is_read(monkeypatch):
    """GROQ_API_KEY_2 (and _3, ...) are read in number order, after GROQ_API_KEY, like the Gemini keys."""
    monkeypatch.setenv('GROQ_API_KEY', 'gsk_first' + 'a' * 20)
    monkeypatch.setenv('GROQ_API_KEY_2', 'gsk_second' + 'b' * 20)
    monkeypatch.setenv('GROQ_API_KEY_10', 'gsk_tenth' + 'c' * 20)
    monkeypatch.setenv('GROQ_API_KEY_3', 'gsk_third' + 'd' * 20)
    monkeypatch.setenv('GROQ_API_KEY_4', '   ')
    monkeypatch.setenv('OPENROUTER_API_KEY_2', 'sk-or-two' + 'e' * 20)
    groq = [key for provider, key in providers.other_keys() if provider == 'groq']
    assert groq == ['gsk_first' + 'a' * 20, 'gsk_second' + 'b' * 20, 'gsk_third' + 'd' * 20, 'gsk_tenth' + 'c' * 20]
    assert ('openrouter', 'sk-or-two' + 'e' * 20) in providers.other_keys()
    assert providers.ai_ready()


def test_second_groq_key_is_listed_by_key_status(monkeypatch):
    monkeypatch.setenv('GROQ_API_KEY', 'gsk_first' + 'a' * 20)
    monkeypatch.setenv('GROQ_API_KEY_2', 'gsk_second' + 'b' * 20)
    listed = [(provider, saved) for _, provider, _, saved in providers.key_list()]
    assert listed == [('groq', False), ('groq', False)]
