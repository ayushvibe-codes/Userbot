"""AFK: the auto-reply and when it switches off."""
import asyncio
import time
from types import SimpleNamespace
from bot.chat import afk
from bot.core import state


def test_afk_stays_on_after_its_own_auto_reply(monkeypatch):
    monkeypatch.setattr(state, 'client', _Client())
    afk.AFK.clear()
    afk.AFK.update(on=True, reason='sleeping', typed='sleeping', since=time.time(), seen={})

    async def run():
        incoming = _Ev('are you there?')
        await afk.afk_reply(incoming)
        assert incoming.sent_text
        await afk.afk_off(_Ev(incoming.sent_text, out=True))   # the echo of our own reply
        assert afk.AFK.get('on')
        await afk.afk_off(_Ev('back now'))                     # a real message from you
        assert not afk.AFK.get('on')

    asyncio.run(run())


class _Client:
    async def get_me(self):
        return SimpleNamespace(id=1)

    async def send_message(self, chat, text=None, **kw):
        return SimpleNamespace(id=1)


class _Ev:
    def __init__(self, text, chat_id=42, out=False):
        self.raw_text, self.chat_id, self.out = text, chat_id, out
        self.is_private, self.is_group, self.mentioned = True, False, False
        self.sent_text = None

    async def get_sender(self):
        return SimpleNamespace(bot=False)

    async def reply(self, text=None, **kw):
        self.sent_text = text
        return SimpleNamespace(id=2)
