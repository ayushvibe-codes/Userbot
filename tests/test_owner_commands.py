import asyncio

import q  # noqa: F401  (collects every command)
from bot.commands import owner, registry
from bot.core import botlog, system, ui


def test_sources_replaces_source():
    assert registry.find('sources') and registry.find('source') is None


def test_logs_off_and_on(fake_client, monkeypatch, no_delays, isolated_config):
    handler = botlog.SavedHandler()
    monkeypatch.setattr(botlog, 'handler', lambda: handler)
    for arg, expected in (('off', False), ('on', True)):
        monkeypatch.setattr(ui, 'arg_of', lambda e, arg=arg: arg)
        asyncio.run(owner.logs_cmd(_Ev()))
        assert handler.enabled is expected and isolated_config.load_cfg()['saved_logs'] is expected


def test_restart_asks_for_a_new_process(monkeypatch, no_delays):
    stopped = []

    async def fake_shutdown(reason):
        stopped.append(reason)
    monkeypatch.setattr(system, 'shutdown', fake_shutdown)
    monkeypatch.setattr(system, 'RESTART', [])
    asyncio.run(owner.restart_cmd(_Ev()))
    assert system.RESTART and stopped == ['.restart command']


class _Ev:
    chat_id = 1

    async def edit(self, *a, **k):
        pass

    async def delete(self):
        pass
