""".dl detection and refusals, .q with typed text, .autopack scope, and progress counts."""
import asyncio
from types import SimpleNamespace

import pytest

from bot.core import progress, settings, ui
from bot.media import relay, stickers
from bot.quotes import cmds


@pytest.mark.parametrize('link,command', [
    ('https://www.instagram.com/reel/a', 'ig'), ('youtu.be/a', 'yt'), ('https://music.youtube.com/watch?v=a', 'yt'),
    ('https://fb.watch/a', 'fb'), ('https://x.com/u/status/1', 'x'), ('https://vm.tiktok.com/a', 'tt'),
    ('https://t.snapchat.com/a', 'snap'), ('https://notx.com/a', None), ('https://youtube.com.evil.io/a', None),
    ('https://evil.io/?u=youtube.com', None),
])
def test_platform_detection(link, command):
    assert relay.detect(f'look {link}')[0] == command


def test_refusals_ignore_progress_notes():
    def reply(text):
        return SimpleNamespace(out=False, media=None, buttons=None, raw_text=text)
    assert relay._refusal(reply('This account is private')) == relay.PRIVATE
    assert relay._refusal(reply('Download failed')) == relay.FAILED
    assert relay._refusal(reply('Downloading, please wait')) is None


def test_typed_quote_is_told_apart_from_flags():
    assert cmds.parse_custom("@TheDetective I'm Great!") == ('@TheDetective', "I'm Great!")
    assert cmds.parse_custom('123456 two\nlines') == (123456, 'two\nlines')
    assert cmds.parse_custom('@someone 3 dark') is None
    assert cmds.parse_custom('123456 4') is None


def test_autopack_scope(fake_client, monkeypatch):
    async def say(*args, **kwargs):
        pass
    monkeypatch.setattr(ui, 'say', say)
    for text, on, only in (('.mmf', True, 'mmf'), ('on', True, ''), ('.q', True, 'q'), ('off', False, '')):
        asyncio.run(stickers.autopack_cmd(SimpleNamespace(
            pattern_match=__import__('re').match(r'(.*)', text))))
        assert (settings.CONFIG['autopack'], settings.CONFIG['autopack_only']) == (on, only)


def test_old_autopck_setting_is_kept():
    assert settings.migrate({'version': 2, 'autopck': True})['autopack'] is True


def test_delete_counts_what_telegram_removed(fake_client):
    async def delete_messages(chat, ids):
        return [SimpleNamespace(pts_count=2)]
    fake_client.delete_messages = delete_messages
    bar = progress.Progress(SimpleNamespace(edit=None, delete=None), 'Deleting', 3)
    asyncio.run(bar.delete(1, [1, 2, 3]))
    assert (bar.done, bar.failed, bar.skipped) == (2, 0, 1)
