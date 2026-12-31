""".purgeme deletes only your own messages: the last n, or all of them after confirmation."""
import asyncio
import re
from types import SimpleNamespace

import pytest

from bot.chat import admin
from bot.moderation import mass


class Ev:
    chat_id, id, is_private = 5, 1000, False

    def __init__(self, arg):
        self.pattern_match = re.match(r'(?is)^\.purgeme(?:\s+(.*))?$', f'.purgeme {arg}'.strip())
        self.deleted = False

    async def edit(self, text, **kwargs):
        pass

    async def delete(self):
        self.deleted = True


@pytest.fixture
def chat(fake_client, monkeypatch):
    mine, gone = [1000, *range(999, 749, -1)], []   # newest first, the command included

    def iter_messages(chat_id, from_user=None, **kwargs):
        assert from_user == 'me'

        async def gen():
            for i in mine:
                yield SimpleNamespace(id=i)
        return gen()

    async def delete_messages(chat_id, ids):
        gone.extend(ids)

    async def no_sleep(seconds):
        pass
    fake_client.iter_messages, fake_client.delete_messages = iter_messages, delete_messages
    monkeypatch.setattr(asyncio, 'sleep', no_sleep)
    mass.PENDING.clear()
    mass.ACTIVE.clear()
    return gone


@pytest.mark.parametrize('arg, count', [('', 1), ('5', 5), ('150', 150)])
def test_last_n(chat, arg, count):
    ev = Ev(arg)
    asyncio.run(admin.purgeme_cmd(ev))
    assert chat == list(range(999, 999 - count, -1)) and ev.deleted


def test_all_needs_confirmation(chat):
    asyncio.run(admin.purgeme_cmd(Ev('all')))
    assert chat == []
    asyncio.run(admin.purgeme_cmd(Ev('yes')))
    assert len(chat) == 250


def test_bad_input_deletes_nothing(chat):
    for arg in ('abc', '0', 'yes'):
        asyncio.run(admin.purgeme_cmd(Ev(arg)))
    assert chat == []
