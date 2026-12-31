"""Every command is registered, answers to its names, and appears in the help guide."""
import asyncio
from types import SimpleNamespace

import q
from bot.chat import admin
from bot.commands import aliases, guide, owner, registry
from bot.core import system, ui


def _all_names():
    return {name for cmd in registry.ALL for name in cmd.names}


def _matches(event, text):
    """Events without a pattern (media and AFK handlers) have pattern None; they never match text."""
    return bool(event.pattern) and event.pattern(text) is not None


def test_every_command_is_registered_outgoing(fake_client):
    q.register(fake_client)
    outgoing = [event for _, event in fake_client.handlers if getattr(event, 'outgoing', False)]
    texts = ['.' + n for n in sorted(_all_names())]
    for text in texts:
        assert any(_matches(e, text) for e in outgoing), f'{text} is not registered'


def test_command_patterns_do_not_overlap_prefixes(fake_client):
    """.q must not run .qset, and .ban must not run .banall."""
    q.register(fake_client)
    outgoing = [event for _, event in fake_client.handlers if getattr(event, 'outgoing', False)]

    def matches(text):
        return sum(1 for e in outgoing if _matches(e, text))
    assert matches('.q hello') == 1
    assert matches('.qhelp') == 0
    assert matches('.ban') == 1
    assert matches('.unknowncommand') == 0


def test_addkey_never_runs_for_other_people(fake_client):
    q.register(fake_client)
    incoming = [event for _, event in fake_client.handlers if getattr(event, 'incoming', False)]
    assert not any(_matches(e, '.addkey gemini AIzaSomething') for e in incoming)


def test_handlers_are_error_safe(fake_client):
    q.register(fake_client)
    for callback, _ in fake_client.handlers:
        assert callback.__name__ == 'run', 'every handler must go through system.safe'


def test_help_lists_every_command():
    missing = [cmd.names[0] for cmd in registry.ALL if f'.{cmd.names[0]}' not in guide.build()]
    assert not missing, f'not in the help guide: {missing}'
    assert all(registry.find(name) is not None for name in _all_names())


def test_help_is_one_message_within_telegram_limit():
    text = guide.build()
    assert isinstance(text, str)
    assert ui.visible_length(text) <= guide.LIMIT


def test_help_sections_are_collapsible():
    text = guide.build()
    assert text.count('<blockquote expandable>') == len(guide.SECTIONS)


def test_sticker_binding_runs_bound_command(fake_client, monkeypatch):
    from bot.core import settings
    q.register(fake_client)
    seen = []

    async def spy(ev):
        seen.append((ev.raw_text, ev.pattern_match.group(1) if ev.pattern_match.re.groups else None))

    monkeypatch.setitem(registry.ROUTES, 'id', (spy, r'id(?:\s+(.*))?'))
    settings.CONFIG['sticker_cmds'] = {'555': '.id 42'}

    class Sticker:
        document = type('D', (), {'id': 555})()
        chat_id = 7
        reply_to_msg_id = None
        out = True
        fwd_from = None
        raw_text = ''

        async def delete(self):
            return None

    asyncio.run(aliases.sticker_alias(Sticker()))
    assert seen == [('.id 42', '42')]


def test_bound_sticker_to_missing_command_explains(fake_client):
    from bot.core import settings
    settings.CONFIG['sticker_cmds'] = {'556': '.gone'}

    class Sticker:
        document = type('D', (), {'id': 556})()
        chat_id = 7
        reply_to_msg_id = None

    asyncio.run(aliases.sticker_alias(Sticker()))
    assert fake_client.sent and 'no longer exists' in fake_client.sent[0].text


def test_safe_wrapper_logs_and_does_not_raise(fake_client, caplog):
    import logging

    async def broken(ev):
        raise RuntimeError('boom')

    class Ev:
        out = False
        fwd_from = None
        raw_text = '.broken secret-argument'

    with caplog.at_level(logging.ERROR):
        asyncio.run(system.safe(broken)(Ev()))
    records = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert records and records[0].task == '.broken'
    assert 'secret-argument' not in str(records[0].__dict__)


def test_stop_is_registered_and_listed():
    assert registry.find('stop') is not None
    assert 'Owner and system' in [s for s, _ in guide.SECTIONS]
    assert '.stop' in guide.build()


def test_stop_cancels_running_actions_but_not_itself():
    from bot.core import system
    system.RUNNING.clear()

    async def long_job(ev):
        await asyncio.sleep(60)

    async def scenario():
        job = asyncio.ensure_future(system._guarded(long_job, _ev('.q 5')))
        system.RUNNING.add(job)
        job.add_done_callback(system.RUNNING.discard)
        await asyncio.sleep(0)
        stop = asyncio.ensure_future(system._guarded(owner.stop_cmd, _ev()))
        system.RUNNING.add(stop)
        stop.add_done_callback(system.RUNNING.discard)
        await stop
        return job.cancelled(), stop.cancelled(), stop.done()

    job_cancelled, stop_cancelled, stop_done = asyncio.run(scenario())
    assert job_cancelled, 'the running action must be cancelled'
    assert not stop_cancelled and stop_done, '.stop must finish, not cancel itself'


def test_stop_clears_tagging(fake_client):
    admin.TAGGING.add(-100)
    asyncio.run(owner.stop_cmd(_ev()))
    assert -100 not in admin.TAGGING


def _ev(text='.stop'):
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    return SimpleNamespace(chat_id=-100, out=True, fwd_from=None, raw_text=text, pattern_match=None,
                           edit=AsyncMock(), delete=AsyncMock(), is_private=False, is_group=True)


def test_tagall_groups_by_number_and_all():
    from bot.chat import admin
    from types import SimpleNamespace
    people = [SimpleNamespace(id=i, first_name=f'Name{i}', last_name=None, username=None, title=None) for i in range(12)]
    assert [len(g) for g in admin._mention_groups(people, 5, 4000)] == [5, 5, 2]
    assert [len(g) for g in admin._mention_groups(people, 1, 4000)] == [1] * 12
    assert len(admin._mention_groups(people, None, 4000)) == 1
    assert len(admin._mention_groups(people, None, 4000)[0]) == 12


def test_tagall_all_messages_never_exceed_telegram_limit():
    """Every .tagall all message must fit Telegram's limit, typed text and emoji names included."""
    from bot.chat import admin
    from bot.core import ui
    from telethon import types
    names = ['X' * 40, 'Zoë 😀 Ünïcode name ' * 2, 'short']
    people = [types.User(id=i + 1, access_hash=1, first_name=names[i % 3])
              for i in range(1500)]
    note = 'hello everyone ' * 6
    groups = admin._mention_groups(people, None, admin.TEXT_LIMIT - ui.units(note) - admin.TAG_SAFETY)
    assert len(groups) > 1
    assert sum(len(g) for g in groups) == 1500
    assert all(ui.units(admin._tag_message(note, [], g)[0]) <= admin.TEXT_LIMIT for g in groups)


def test_tagall_keeps_formatting():
    from bot.chat import admin
    from bot.core import ui
    from telethon import types
    from types import SimpleNamespace
    raw = '.tagall 3 😀 big news'
    start = ui.units(raw[:raw.index('big')])
    message = SimpleNamespace(message=raw, entities=[types.MessageEntitySpoiler(start, 3),
                                                      types.MessageEntityBlockquote(0, ui.units(raw))])
    text, entities = admin._typed_after(message, admin.TAG_HEAD.match(raw).end())
    assert text == '😀 big news'
    assert [(e.offset, e.length) for e in entities] == [(3, 3), (0, ui.units(text))]


def test_help_is_the_only_guide_and_lists_every_command(fake_client):
    """.help lists every command's main name (aliases are shown by .help <command>), so it is the single guide."""
    text = guide.build()
    for cmd in registry.ALL:
        assert f'.{cmd.names[0]}' in text, f'.{cmd.names[0]} is missing from .help'


def test_shutdown_replaces_qoff(fake_client):
    patterns = _registered(fake_client)
    assert any(p and p('.shutdown') for p in patterns)
    assert not any(p and p('.qoff') for p in patterns)
    assert registry.find('shutdown') is not None
    assert registry.find('qoff') is None
    assert '.shutdown' in guide.build()


def _registered(fake_client):
    q.register(fake_client)
    return [event.pattern for _, event in fake_client.handlers if getattr(event, 'outgoing', False)]


def test_ghelp_is_gone(fake_client):
    patterns = _registered(fake_client)
    assert not any(p and p('.ghelp') for p in patterns)
    assert 'ghelp' not in guide.build().lower()
    assert registry.find('ghelp') is None


def test_full_help_stays_within_telegram_entity_limit():
    import q  # noqa: F401  (collects every command)
    from bot.commands import guide
    from bot.core import markup
    assert len(markup.parse(guide.build())[1]) <= 100


def test_safe_accepts_deleted_message_events():
    seen = []

    async def handler(ev):
        seen.append(ev)

    asyncio.run(system.safe(handler)(SimpleNamespace(deleted_ids=[1])))
    assert len(seen) == 1
