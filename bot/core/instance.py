"""One copy of the bot on Telegram at a time.

A Render deploy starts the new copy while the old one is still running. Two copies using one TG_SESSION
make Telegram cancel the session (AuthKeyDuplicatedError). With MONGODB_URL set, the new copy asks the old
one to disconnect and waits for it. Without MongoDB, use .shutdown before a deploy, or set START_DELAY.
"""
import asyncio
import json
import logging
import time
import uuid

from bot.core import store

log = logging.getLogger(__name__)
ME = uuid.uuid4().hex
LIVE, NEXT = '_instance_live', '_instance_next'   # who is on Telegram, and who started last
BEAT = 5       # seconds between signs of life
STALE = 30     # a copy silent this long is gone


def _get(name):
    text = store.read(name)
    return json.loads(text) if text else {}


def _put(name, **data):
    store.write(name, json.dumps(data))


async def acquire(limit=120):
    """Ask any running copy to leave, wait until it has, then claim the place. Does nothing without MongoDB."""
    if not store.enabled():
        return
    try:
        await asyncio.to_thread(_put, NEXT, owner=ME)
        give_up = time.monotonic() + limit
        while time.monotonic() < give_up:
            live = await asyncio.to_thread(_get, LIVE)
            if live.get('owner') in (None, ME) or time.time() - live.get('beat', 0) > STALE:
                break
            log.info('Waiting for the old copy to disconnect')
            await asyncio.sleep(BEAT)
        await asyncio.to_thread(_put, LIVE, owner=ME, beat=time.time())
    except Exception:
        log.warning('Could not check for another copy', exc_info=True)


async def keep(replaced):
    """Stay marked as running. Calls `await replaced()` once a newer copy has started."""
    if not store.enabled():
        return
    while True:
        try:
            if (await asyncio.to_thread(_get, NEXT)).get('owner', ME) != ME:
                break
            await asyncio.to_thread(_put, LIVE, owner=ME, beat=time.time())
        except Exception:
            log.warning('Could not check for another copy', exc_info=True)
        await asyncio.sleep(BEAT)
    await replaced()


async def release():
    """Say this copy has left Telegram, so a waiting copy can connect at once."""
    if not store.enabled():
        return
    try:
        if (await asyncio.to_thread(_get, LIVE)).get('owner') == ME:
            await asyncio.to_thread(_put, LIVE, owner=None)
    except Exception:
        log.warning('Could not release the running mark', exc_info=True)
