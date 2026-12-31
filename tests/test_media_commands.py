"""Media commands: .stt (speech to text), .ocr, and the replies they accept."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock
from bot.ai import assistant, providers
import pytest

pytestmark = pytest.mark.usefixtures('no_delays')


def test_media_reply_refuses_files_over_the_limit():
    doc = SimpleNamespace(mime_type='audio/mpeg')
    reply = SimpleNamespace(media=True, voice=None, audio=None, document=doc, photo=None,
                            file=SimpleNamespace(size=assistant.MEDIA_LIMIT + 1))
    media, why = asyncio.run(assistant.media_reply(_ev(reply=reply), 'audio'))
    assert media is None and 'over 15 MB' in why


def _ev(reply=None):
    return SimpleNamespace(chat_id=-100, out=True, fwd_from=None, raw_text='.cmd', pattern_match=None,
                           edit=AsyncMock(), delete=AsyncMock(), is_private=False, is_group=True,
                           get_reply_message=AsyncMock(return_value=reply))


def test_media_reply_rejects_a_plain_text_message_for_audio():
    reply = SimpleNamespace(media=None, voice=None, audio=None, document=None, photo=None, file=None)
    media, why = asyncio.run(assistant.media_reply(_ev(reply=reply), 'audio'))
    assert media is None and 'Reply to' in why


def test_ocr_without_a_reply_asks_for_one(monkeypatch):
    monkeypatch.setattr(providers, 'all_keys', lambda: [('key', 'project')])
    ev = _ev(reply=None)
    asyncio.run(assistant.ocr_cmd(ev))
    assert 'Reply to a voice message, audio file or image' in _sent_text(ev)


def _sent_text(ev):
    return ' '.join(str(c.args[0]) for c in ev.edit.await_args_list if c.args)


def test_transcribe_without_a_key_says_so(monkeypatch):
    monkeypatch.setattr(providers, 'all_keys', lambda: [])
    ev = _ev()
    asyncio.run(assistant.stt_cmd(ev))
    assert 'Add one with' in _sent_text(ev)
