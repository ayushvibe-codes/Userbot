"""Spoilers and the sources line: real Telegram spoiler entities, correct offsets, never raw tags."""
import asyncio
from telethon import types

from bot.core import markup, ui


def _slice(plain, offset, length):
    """The text an entity covers. Telegram counts offsets in UTF-16 units, so the text is sliced the same way."""
    units = plain.encode('utf-16-le')
    return units[2 * offset:2 * (offset + length)].decode('utf-16-le')


def _spans(plain, entities, kind):
    return [_slice(plain, e.offset, e.length) for e in entities if isinstance(e, kind)]


def test_spoiler_becomes_an_entity_over_the_right_text():
    plain, entities = markup.parse('Answer: <sp>the secret</sp> done')
    assert plain == 'Answer: the secret done'
    assert _spans(plain, entities, types.MessageEntitySpoiler) == ['the secret']


def test_offsets_are_right_after_emoji_that_take_two_units():
    plain, entities = markup.parse('😀 <b>bold</b> <sp>hidden</sp>')
    assert _spans(plain, entities, types.MessageEntityBold) == ['bold']
    assert _spans(plain, entities, types.MessageEntitySpoiler) == ['hidden']


def test_sources_line_is_italic_blockquote_spoiler_with_links():
    text = markup.sources([('Wikipedia', 'https://en.wikipedia.org/wiki/Fox'), ('Pixabay', None)])
    plain, entities = markup.parse(text)
    assert plain.strip() == 'Sources: Wikipedia · Pixabay'
    kinds = {type(e).__name__ for e in entities}
    assert {'MessageEntityBlockquote', 'MessageEntityItalic', 'MessageEntitySpoiler', 'MessageEntityTextUrl'} <= kinds


def test_no_sources_gives_no_line():
    assert markup.sources([]) == ''
    assert markup.sources([('', None)]) == ''


def test_sources_are_not_repeated():
    text = markup.sources([('Pixabay', None), ('pixabay', None)])
    assert markup.parse(text)[0].count('Pixabay') == 1


class _Ev:
    chat_id = 1
    reply_to_msg_id = None

    def __init__(self):
        self.sent = []

    async def edit(self, text, **kwargs):
        self.sent.append((text, kwargs))


def test_ui_say_sends_spoilers_as_entities_not_tags(monkeypatch):
    ev = _Ev()
    asyncio.run(ui.say(ev, ui.card('Ask', ['Answer text']) + markup.sources([('Wikipedia', None)])))
    text, kwargs = ev.sent[-1]
    assert '<sp>' not in text and '<blockquote>' not in text
    assert any(isinstance(e, types.MessageEntitySpoiler) for e in kwargs['formatting_entities'])
