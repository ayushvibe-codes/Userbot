"""The inline image bots: asked in order, one query per name, never named in what is sent."""
import asyncio
import io
from types import SimpleNamespace
from unittest.mock import AsyncMock

from PIL import Image
from telethon import types

from bot.core import state
from bot.web import images, search


def _item():
    data = io.BytesIO()
    Image.new('RGB', (300, 300)).save(data, 'PNG')

    async def download_media(file):
        with open(file, 'wb') as f:
            f.write(data.getvalue())
        return file
    return SimpleNamespace(result=None, photo=types.Photo(id=1, access_hash=2, file_reference=b'', date=None, dc_id=1,
                                                          sizes=[types.PhotoSize('x', 300, 300, 1)]),
                           document=None, download_media=download_media)


def _record(monkeypatch, fake_client):
    async def send_file(chat, file, **kwargs):
        fake_client.files.append(SimpleNamespace(file=file, kwargs=kwargs))
    monkeypatch.setattr(fake_client, 'send_file', send_file)


def _bots(monkeypatch, fake_client, answers):
    asked = []
    _record(monkeypatch, fake_client)

    async def inline_query(bot, query):
        asked.append((bot, query))
        return [_item()] if bot in answers else []
    monkeypatch.setattr(fake_client, 'inline_query', inline_query, raising=False)
    monkeypatch.setattr(state, 'client', fake_client)
    monkeypatch.setattr(images, 'CHAT_BOTS', ())
    return asked


def _ev(text):
    return SimpleNamespace(chat_id=1, reply_to_msg_id=None, delete=AsyncMock(), edit=AsyncMock(),
                           pattern_match=SimpleNamespace(re=SimpleNamespace(groups=1), group=lambda n: text),
                           get_reply_message=AsyncMock(return_value=None))


def test_google_bot_is_first_and_bot_names_are_hidden(fake_client, monkeypatch):
    asked = _bots(monkeypatch, fake_client, {'gmagebot'})
    asyncio.run(images.img_cmd(_ev('Gojo')))
    assert asked == [('gmagebot', 'Gojo')]
    caption = fake_client.files[0].kwargs['caption']
    assert 'Source: 300x300 • Google' in caption and 'gmagebot' not in caption.lower()


def test_pic_is_second_and_labelled_yandex(fake_client, monkeypatch):
    asked = _bots(monkeypatch, fake_client, {'pic'})
    asyncio.run(images.img_cmd(_ev('Gojo')))
    assert [bot for bot, _ in asked] == ['gmagebot', 'pic']
    assert 'Yandex' in fake_client.files[0].kwargs['caption']


def test_comparison_searches_each_name_in_turn(fake_client, monkeypatch, tmp_path):
    asked = _bots(monkeypatch, fake_client, {'pic'})
    _, query = search.parse("Who's Better Gojo vs Sukuna", '')
    found = asyncio.run(search._pictures(search._sides(query), str(tmp_path)))
    assert asked == [('pic', 'Gojo'), ('pic', 'Sukuna')] and all(found) and found[0] != found[1]


def test_chat_bot_photo_is_copied_without_upload_and_album_gives_one(fake_client, monkeypatch):
    photo = types.Photo(id=1, access_hash=2, file_reference=b'', date=None, dc_id=1,
                        sizes=[types.PhotoSize('x', 800, 600, 1)])
    replies = [SimpleNamespace(id=n, out=False, photo=photo, document=None, reply_to_msg_id=10, raw_text='') for n in (12, 11)]

    async def send_message(chat, text, **kw):
        return SimpleNamespace(id=10)

    async def get_messages(chat, **kw):
        return replies
    _record(monkeypatch, fake_client)
    for name, fn in (('send_message', send_message), ('get_messages', get_messages)):
        monkeypatch.setattr(fake_client, name, fn, raising=False)
    monkeypatch.setattr(state, 'client', fake_client)
    for name in ('CHAT_POLL', 'CHAT_SETTLE', 'CHAT_KEEP'):
        monkeypatch.setattr(images, name, 0)
    monkeypatch.setattr(images, 'CHAT_SECONDS', 1)
    asyncio.run(images.img_cmd(_ev('Gojo (2)')))
    assert len(fake_client.files) == 1 and len(fake_client.files[0].file) == 2   # copied, not uploaded
    assert '800x600 • Google' in str(fake_client.files[0].kwargs['caption'])


def test_waits_through_loading_sends_the_text_once_and_ignores_older_albums(fake_client, monkeypatch):
    def message(number, reply_to, text='', photo=None):
        return SimpleNamespace(id=number, out=False, reply_to_msg_id=reply_to, raw_text=text, photo=photo)
    old = message(11, 5, photo='old')
    loading = message(12, 10, 'Loading the results... (this may take a minute or two)')
    polls, sent = [], []

    async def send_message(chat, text, **kw):
        sent.append(text)
        return SimpleNamespace(id=10)

    async def get_messages(chat, **kw):
        polls.append(1)
        album = [message(14, 10, photo='second'), message(13, 10, photo='first')] if len(polls) > 3 else []
        return album + [loading, old]
    monkeypatch.setattr(fake_client, 'send_message', send_message, raising=False)
    monkeypatch.setattr(fake_client, 'get_messages', get_messages, raising=False)
    monkeypatch.setattr(state, 'client', fake_client)
    for name, value in (('CHAT_POLL', 0), ('CHAT_SETTLE', 0), ('CHAT_SECONDS', 5), ('CHAT_KEEP', 99)):
        monkeypatch.setattr(images, name, value)

    async def twice():
        first = await images._ask_bot('gmagebot', 'Akaza', 2)
        return first, await images._ask_bot('gmagebot', 'Akaza', 2)
    first, again = asyncio.run(twice())
    assert [m.photo for m in first] == ['first', 'second'] and again == first and sent == ['Akaza']
