"""Only one copy on Telegram: .shutdown stands by on Render, and a newer copy takes over through MongoDB."""
import asyncio
import os
import signal

import pytest

import q
from bot.core import instance, store, system
from tests.test_startup import started  # noqa: F401  (fixture)


class Memory:
    def __init__(self):
        self.docs = {}

    def find_one(self, query):
        return self.docs.get(query['_id'])

    def replace_one(self, query, doc, upsert=False):
        self.docs[query['_id']] = doc


@pytest.fixture
def mongo(monkeypatch):
    monkeypatch.setenv('MONGODB_URL', 'mongodb://test')
    monkeypatch.setattr(store, '_collection', Memory())
    monkeypatch.setattr(instance, 'BEAT', 0.01)


@pytest.mark.parametrize('render', [True, False])
def test_shutdown_stands_by_only_on_render(monkeypatch, render):
    monkeypatch.setattr(system, 'STANDBY', [])
    monkeypatch.delenv('RENDER', raising=False)
    if render:
        monkeypatch.setenv('RENDER', 'true')
    system.stand_by()
    assert bool(system.STANDBY) is render


def test_standby_keeps_the_process_until_sigterm(started, monkeypatch):  # noqa: F811
    monkeypatch.setenv('RENDER', 'true')
    monkeypatch.setattr(system, 'STANDBY', [])
    monkeypatch.setattr(system, '_stopping', [])

    async def command():
        system.stand_by()
        await system.shutdown('.shutdown command')
    started.run_until_disconnected = command

    async def scenario():
        main = asyncio.ensure_future(q.main())
        await asyncio.sleep(0.5)
        assert not main.done() and started.disconnected
        os.kill(os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(main, 5)
    asyncio.run(scenario())


def test_new_copy_waits_for_the_old_one_to_leave(mongo):
    instance._put(instance.LIVE, owner='old', beat=10 ** 12)

    async def scenario():
        newer = asyncio.ensure_future(instance.acquire())
        await asyncio.sleep(0.05)
        assert not newer.done() and instance._get(instance.NEXT)['owner'] == instance.ME
        instance._put(instance.LIVE, owner=None)   # the old copy has disconnected
        await asyncio.wait_for(newer, 2)
        assert instance._get(instance.LIVE)['owner'] == instance.ME
    asyncio.run(scenario())


def test_old_copy_leaves_when_a_newer_one_starts(mongo):
    left = []

    async def replaced():
        left.append(True)

    async def scenario():
        await instance.acquire()
        watcher = asyncio.ensure_future(instance.keep(replaced))
        await asyncio.sleep(0.05)
        assert not left
        instance._put(instance.NEXT, owner='newer')
        await asyncio.wait_for(watcher, 2)
        await instance.release()
        assert left and instance._get(instance.LIVE)['owner'] is None
    asyncio.run(scenario())


def test_a_dead_copy_is_not_waited_for(mongo):
    instance._put(instance.LIVE, owner='crashed', beat=0)
    asyncio.run(asyncio.wait_for(instance.acquire(), 2))
    assert instance._get(instance.LIVE)['owner'] == instance.ME
