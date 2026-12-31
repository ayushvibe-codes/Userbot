"""Startup and shutdown through the real main(): start and stop reach Saved Messages, bad config stops cleanly."""
import asyncio

import pytest

import q
from bot.core import system


@pytest.fixture
def started(fake_client, monkeypatch, tmp_path):
    monkeypatch.setenv('API_ID', '12345')
    monkeypatch.setenv('API_HASH', 'f' * 32)
    monkeypatch.setenv('PORT', '0')
    monkeypatch.delenv('TG_SESSION', raising=False)
    monkeypatch.setattr(q.pacing, 'PacedClient', lambda *a, **k: fake_client)
    return fake_client


def test_start_and_stop_events_reach_saved_messages(started):
    async def run_then_stop():
        # Stand-in for the connected session: it stops when the bot is told to shut down
        await system.shutdown('test run')
    started.run_until_disconnected = run_then_stop

    asyncio.run(q.main())

    texts = [m.text for m in started.sent]
    assert any('Userbot started' in t and '<pre>' in t for t in texts), texts
    assert any('Userbot stopped' in t and 'Reason: test run' in t for t in texts), texts
    assert started.disconnected is True


def test_start_event_reports_commands(started):
    async def run_then_stop():
        await system.shutdown('test run')
    started.run_until_disconnected = run_then_stop
    asyncio.run(q.main())
    start = next(m.text for m in started.sent if 'Userbot started' in m.text)
    assert 'Commands: ' in start


def test_corrupt_config_stops_startup_without_contacting_telegram(started, tmp_path, monkeypatch):
    from bot.core import settings
    with open(settings.CFG, 'w') as f:
        f.write('{"id": 1,')
    with pytest.raises(SystemExit):
        asyncio.run(q.main())
    assert started.sent == []
    with open(settings.CFG) as f:
        assert f.read() == '{"id": 1,'


def test_saved_messages_never_contain_the_api_hash(started):
    async def run_then_stop():
        await system.shutdown('test run')
    started.run_until_disconnected = run_then_stop
    asyncio.run(q.main())
    assert all('f' * 32 not in (m.text or '') for m in started.sent)


def test_connect_gives_up_with_a_clear_message():
    import q
    import pytest

    class Dup(Exception):
        pass

    class Client:
        async def connect(self):
            raise Dup('always')

    with pytest.raises(SystemExit) as info:
        asyncio.run(q.connect_checked(Client(), attempts=2, wait=0, duplicate_errors=(Dup,)))
    assert 'another copy' in str(info.value)


def test_connect_retries_while_another_copy_holds_the_session():
    import q

    class Dup(Exception):
        pass

    class Client:
        calls = 0

        async def connect(self):
            Client.calls += 1
            if Client.calls < 3:
                raise Dup('same session in use')

        async def is_user_authorized(self):
            return True

    assert asyncio.run(q.connect_checked(Client(), attempts=5, wait=0, duplicate_errors=(Dup,))) is True
    assert Client.calls == 3
