"""Sticker shortcuts: bind a sticker to a command, route two-word commands, and .setcmd rules."""
import asyncio
from bot.commands import aliases, registry
from bot.core import settings, ui


def test_setcmd_still_rejects_unknown_command(fake_client, monkeypatch):
    shown = _no_wait_say(monkeypatch)
    class Reply:
        sticker = True
        document = type('D', (), {'id': 903})()

    class Ev:
        raw_text = '.setcmd .c nonsense'
        chat_id = 7
        reply_to_msg_id = None

        async def get_reply_message(self):
            return Reply()

        async def delete(self):
            return None

    import re
    ev = Ev()
    ev.pattern_match = re.match(r'(?is)^\.setcmd(?:\s+(.*))?$', ev.raw_text)
    asyncio.run(aliases.setcmd_cmd(ev))
    assert '903' not in settings.CONFIG.get('sticker_cmds', {})
    assert shown and 'No command named' in shown[0]


def _no_wait_say(monkeypatch):
    """ui.say waits out its auto-delete timer; the tests only need the message, so skip the wait."""
    shown = []

    async def say(ev, text, *a, **k):
        shown.append(text)

    monkeypatch.setattr(ui, 'say', say)
    return shown


def test_setcmd_accepts_two_word_command(fake_client, monkeypatch):
    _no_wait_say(monkeypatch)
    class Reply:
        sticker = True
        document = type('D', (), {'id': 902})()

    class Ev:
        raw_text = '.setcmd .c active'
        pattern_match = None
        chat_id = 7
        reply_to_msg_id = None

        async def get_reply_message(self):
            return Reply()

        async def edit(self, *a, **k):
            return None

        async def delete(self):
            return None

    ev = Ev()
    import re
    ev.pattern_match = re.match(r'(?is)^\.setcmd(?:\s+(.*))?$', ev.raw_text)
    asyncio.run(aliases.setcmd_cmd(ev))
    assert settings.CONFIG.get('sticker_cmds', {}).get('902') == '.c active'


def test_real_routes_map_each_chart_command_to_its_own_handler():
    import q
    from bot.charts import activity

    class Client:
        def add_event_handler(self, *a, **k):
            pass
    q.register(Client())
    handler, _ = registry.find_route('.c active')
    assert handler is activity.cactive_cmd
    handler, _ = registry.find_route('.c today')
    assert handler is activity.ctoday_cmd


def test_sticker_bound_to_two_word_command_runs_that_command(fake_client, monkeypatch):
    import q
    q.register(fake_client)
    seen = []

    async def spy(ev):
        seen.append(ev.raw_text)

    monkeypatch.setattr(registry, 'ROUTES', {'c active': (spy, r'c\s+active(?:\s+(.*))?'),
                                             'c today': (lambda ev: None, r'c\s+today(?:\s+(.*))?')})
    settings.CONFIG['sticker_cmds'] = {'901': '.c active'}
    asyncio.run(aliases.sticker_alias(_sticker(901)))
    assert seen == ['.c active']


def _sticker(doc_id, chat=7):
    class Sticker:
        document = type('D', (), {'id': doc_id})()
        chat_id = chat
        reply_to_msg_id = None
        out = True
        fwd_from = None
        raw_text = ''

        async def delete(self):
            return None
    return Sticker()
