import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from telethon import types

from bot.chat import admin
from bot.core import state


class Client:
    def __init__(self):
        self.send_message, self.send_file = AsyncMock(), AsyncMock()

    async def iter_participants(self, chat, limit=None):
        for i in range(7):
            yield types.User(id=i + 1, access_hash=1, first_name=f'N{i}')

    async def get_me(self):
        return SimpleNamespace(premium=False)


def run(monkeypatch, raw, media=None, reply=None):
    client = Client()
    monkeypatch.setattr(state, 'client', client)
    monkeypatch.setattr(admin, 'pace', lambda: 0)
    message = SimpleNamespace(message=raw, entities=[], media=media)
    ev = SimpleNamespace(raw_text=raw, chat_id=-1, message=message, reply_to_msg_id=reply, delete=AsyncMock(), is_private=False,
                         is_group=True, pattern_match=SimpleNamespace(group=lambda n: raw[8:], re=SimpleNamespace(groups=1)))
    asyncio.run(admin.tagall_cmd(ev))
    ev.delete.assert_awaited_once()
    return client


def test_replies_to_the_replied_message(monkeypatch):
    client = run(monkeypatch, '.tagall hi', reply=55)
    assert client.send_message.await_count == 2
    assert all(call.kwargs['reply_to'] == 55 for call in client.send_message.await_args_list)
    assert client.send_message.await_args_list[0].args[1].startswith('hi\n\nN0 N1')


def test_attached_picture_is_sent_with_the_caption(monkeypatch):
    photo = types.MessageMediaPhoto()
    client = run(monkeypatch, '.tagall look', media=photo)
    assert client.send_file.await_count == 2
    assert client.send_file.await_args.args[1] is photo
    client.send_message.assert_not_awaited()


def test_bound_sticker_sends_the_bound_text_not_the_sticker(monkeypatch):
    client = Client()
    monkeypatch.setattr(state, 'client', client)
    monkeypatch.setattr(admin, 'pace', lambda: 0)
    ev = SimpleNamespace(raw_text='.tagall wake up', message=SimpleNamespace(message='', entities=[], media=object()),
                         chat_id=-1, reply_to_msg_id=None, delete=AsyncMock(), is_private=False, is_group=True,
                         pattern_match=SimpleNamespace(group=lambda n: 'wake up', re=SimpleNamespace(groups=1)))
    asyncio.run(admin.tagall_cmd(ev))
    assert client.send_message.await_args.args[1].startswith('wake up')
    client.send_file.assert_not_awaited()
