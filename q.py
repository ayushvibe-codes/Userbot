"""Userbot entry point.

Connects the Telegram client, registers every command, and serves the health check.
The code lives in the bot/ package; README.md describes the layout.
"""
import asyncio
import logging
import os
import signal
import sys
from concurrent.futures import ThreadPoolExecutor

from bot.core import lean  # noqa: F401  (must come before telethon)
from telethon.errors import AuthKeyDuplicatedError
from telethon.sessions import StringSession

from bot.ai import assistant, imagegen, videogen
from bot.chat import admin, afk, ghostmode, logchannel
from bot.charts import activity, askcard, groupcard, profile, sumcard
from bot.commands import aliases, guide, owner, registry
from bot.core import botlog, instance, logchat, pacing, settings, state, store, system
from bot.media import mmf, stickers, summon, voice
from bot.media import relay
from bot.moderation import actions, mass
from bot.quotes import cmds, fonts
from bot.utilities import calc, info, latency, qr, translate, weather
from bot.web import images, search, telegraph

log = logging.getLogger('bot.main')

# Feature modules, in the order their commands appear in .help. Each one lists its commands in COMMANDS
# (and event handlers in LISTENERS): that list is the only place a command is declared.
MODULES = (
    cmds, stickers, actions, mass, admin, ghostmode, logchannel, activity, groupcard, profile, askcard, sumcard, info, calc, weather, translate, latency,
    voice, mmf, images, relay, summon, qr, assistant, imagegen, videogen, search, telegraph, afk, aliases, guide, owner,
)
COMMANDS, LISTENERS = registry.collect(MODULES)


def register(client):
    """Attach every command and listener to the Telegram client."""
    registry.register(client, COMMANDS, LISTENERS)


def session():
    """TG_SESSION (from gen_session.py) on Render; a local file session otherwise."""
    value = os.environ.get('TG_SESSION')
    if not value:
        return settings.DATA + '/quote'
    try:
        return StringSession(value)
    except ValueError:
        raise SystemExit('TG_SESSION is not a valid session string. Run gen_session.py again and update TG_SESSION on Render.') from None


async def send_saved(text):
    """Delivers one log event to the log channel or Saved Messages (see botlog.py)."""
    await logchat.send('send_message', text, parse_mode='html', link_preview=False)


async def connect_checked(client, attempts=8, wait=20, duplicate_errors=(AuthKeyDuplicatedError,)):
    """Connect and check the session. On Render, a redeploy starts the new copy while the old one is still
    shutting down, and both use the same session: Telegram refuses the second one with
    AuthKeyDuplicatedError. Wait and retry instead of crashing, so the old copy has time to disconnect."""
    for attempt in range(1, attempts + 1):
        try:
            await client.connect()
            return await client.is_user_authorized()
        except duplicate_errors:
            if attempt == attempts:
                raise SystemExit('The session is still in use by another copy after several minutes. '
                                 'Stop the other copy (old deploy, Termux, another host), then redeploy.') from None
            log.warning('Session in use by another copy (old deploy still stopping?); retry %d of %d in %ds',
                        attempt, attempts, wait)
            await asyncio.sleep(wait)


async def start_delay():
    """START_DELAY seconds of waiting before connecting, so an old copy can end first. Not after .restart."""
    value = os.environ.get('START_DELAY', '').strip()
    if value.isdigit() and not os.environ.pop('RESTARTED', None) and not store.enabled():
        log.info('Waiting %s seconds before connecting (START_DELAY)', value)
        await asyncio.sleep(int(value))


async def replaced():
    """A newer copy (a new deploy) has started: leave Telegram to it."""
    system.stand_by()
    await system.shutdown('a newer copy started')


async def main():
    # a few reused worker threads are enough, and each extra one costs RAM
    asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(max_workers=10, thread_name_prefix='work'))
    handler = botlog.setup()
    system.start_health_server()
    settings.prepare_dirs()
    state.SLOTS = asyncio.Semaphore(settings.QUOTE_CONCURRENCY)
    if store.enabled():
        try:
            store.check()
        except Exception as e:
            log.critical('MONGODB_URL is set but MongoDB cannot be reached (%s). The bot is not starting, so no saved data is overwritten.', type(e).__name__)
            raise SystemExit(1) from e
    try:
        settings.CONFIG.update(settings.load_cfg())
    except settings.ConfigError as e:
        log.critical('%s', e)
        raise SystemExit(1) from e
    if settings.CONFIG.get('saved_logs') is not None:   # .logs on/off wins over SAVED_LOGS
        handler.enabled = settings.CONFIG['saved_logs']
    api_id, api_hash = settings.load_api()
    botlog.add_secret(api_hash)
    botlog.add_secret(os.environ.get('TG_SESSION'))
    botlog.add_secret(os.environ.get('MONGODB_URL'))
    botlog.add_secret(os.environ.get('FAL_KEY'))
    await start_delay()
    await instance.acquire()
    state.client = pacing.PacedClient(session(), api_id, api_hash)
    register(state.client)
    if not await connect_checked(state.client):
        if not sys.stdin.isatty():
            raise SystemExit('Not logged in. Set TG_SESSION (run gen_session.py on your PC) and redeploy.')
        await state.client.start()
    handler.attach(asyncio.get_running_loop(), send_saved)
    state.spawn(asyncio.to_thread(fonts.warm))   # read Noto character maps off the loop
    log.info('Fonts: %s', fonts.status())
    # Render sends SIGTERM on redeploy: send the stop event and disconnect cleanly
    loop = asyncio.get_running_loop()
    ended = asyncio.Event()

    def end(sig):
        ended.set()
        state.spawn(system.shutdown(signal.Signals(sig).name))

    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, end, sig)
    watcher = asyncio.ensure_future(instance.keep(replaced))
    botlog.notify('Userbot started', icon='🟢', lines=[
        f'Commands: {sum(len(c.names) for c in COMMANDS)}',
        f'Saved Messages logs: {"on" if handler.enabled else "off"}'])
    reason = 'connection closed'
    try:
        await state.client.run_until_disconnected()
    except Exception:
        reason = 'crashed'
        log.error('Userbot crashed', exc_info=True, extra={'task': 'main loop', 'title': 'Userbot crashed'})
        raise
    finally:
        await system.shutdown(reason)   # no-op when .shutdown or a signal already stopped the bot
        watcher.cancel()                # before release, or a last heartbeat could claim the place again
        await instance.release()
        ghostmode.clear()               # saved DM files would otherwise stay on disk after .restart
    if system.STANDBY and not ended.is_set():
        log.info('Standing by, disconnected from Telegram, until Render ends this process')
        await ended.wait()


if __name__ == '__main__':
    asyncio.run(main())
    if system.RESTART:   # .restart: same command line, same environment, fresh code
        os.environ['RESTARTED'] = '1'
        os.execv(sys.executable, [sys.executable, *sys.argv])
