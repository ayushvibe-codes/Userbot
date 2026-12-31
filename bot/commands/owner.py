"""Owner commands: .status, .stop, .shutdown, .restart and .logs."""
import html
import time
import asyncio
import psutil
from bot.ai import providers, quota
from bot.core import botlog, settings, state, store, system, ui
from bot.chat import admin
from bot.utilities.latency import telegram_ping_ms
from bot.commands.registry import Command


def fmt_uptime(seconds):
    """30 hours, 40 minutes, 13 seconds -> 30h:40m:13s."""
    hours, rest = divmod(int(seconds), 3600)
    minutes, secs = divmod(rest, 60)
    return f'{hours}h:{minutes:02d}m:{secs:02d}s'


async def status_cmd(ev):
    """.status: uptime, RAM, CPU, disk, Telegram ping, where data is stored, log status, and AI usage."""
    me = await state.client.get_me()
    name = me.first_name or 'Userbot'   # escaped once, with the whole block, below
    cpu = await asyncio.to_thread(psutil.cpu_percent, 0.5)
    ram = psutil.virtual_memory().percent
    disk = psutil.disk_usage(settings.DATA).percent
    ping = await telegram_ping_ms()
    handler = botlog.handler()
    logs = f'{"on" if handler is not None and handler.enabled else "off"}'
    if handler is not None:
        logs += f' · {handler.errors} errors since start'
    storage = 'MongoDB' if store.enabled() else 'Local files (reset on restart)'
    keys = providers.key_list()
    gemini_keys = sum(1 for _, provider, _, _ in keys if provider == 'gemini')
    me_task = asyncio.current_task()
    running = sum(1 for task in system.RUNNING if task is not me_task and not task.done())
    lines = [f'{name}\'s Bot Status', '',
             f'↬ Uptime : {fmt_uptime(time.time() - system.STARTED)}',
             f'↬ RAM : {ram:.1f}%',
             f'↬ CPU : {cpu:.1f}%',
             f'↬ Disk : {disk:.1f}%',
             f'↬ Telegram API Ping : {ping:.0f}ms',
             f'↬ Storage : {storage}',
             f'↬ Log status : {logs}',
             '',
             f'↬ Running actions : {running}',
             f'↬ AI keys : {gemini_keys} Gemini, {len(keys) - gemini_keys} Groq or OpenRouter',
             f'↬ Gemini since start : {quota.STATS["calls"]} calls, {quota.STATS["tokens"]} tokens']
    # One code block: monospace, aligned, and easy to copy
    await ui.say(ev, '<pre>' + html.escape('\n'.join(lines), False) + '</pre>', 45)


async def stop_cmd(ev):
    """.stop: cancel every userbot action still running (tagging, quotes, AI, voice, images, ...)."""
    me = asyncio.current_task()
    running = [task for task in system.RUNNING if task is not me and not task.done()]
    for task in running:
        task.cancel()
    admin.TAGGING.clear()
    if not running:
        return await ui.say(ev, ui.card('Nothing running', ['No action to stop']), 4)
    await ui.say(ev, ui.card('Stopped', [f'Stopped {len(running)} running action{"s" if len(running) != 1 else ""}']), 4)


async def off_cmd(ev):
    note = 'Deploy or restart the service to resume'
    await ui.say(ev, ui.card('Stopping', [note]), 3)
    system.stand_by()
    await system.shutdown('.shutdown command')


async def restart_cmd(ev):
    """.restart: disconnect cleanly, then start the bot again in the same process."""
    await ui.say(ev, ui.card('Restarting', ['Back in a few seconds']), 3)
    system.RESTART.append(True)
    await system.shutdown('.restart command')


async def logs_cmd(ev):
    """.logs [on|off]: start or stop the logs sent to Saved Messages. The choice is saved."""
    arg = ui.arg_of(ev).lower()
    handler = botlog.handler()
    if arg in ('on', 'off'):
        settings.CONFIG['saved_logs'] = arg == 'on'
        settings.save_cfg(settings.CONFIG)
        if handler is not None:
            handler.enabled = arg == 'on'
    elif arg:
        return await ui.say(ev, ui.card('Usage', ['<code>.logs on</code> · <code>.logs off</code>']), 8)
    default = handler.enabled if handler is not None else botlog.saved_enabled()
    on = settings.CONFIG.get('saved_logs')
    on = default if on is None else on
    await ui.say(ev, ui.card('Saved Messages logs', [f'Logging: <b>{"on" if on else "off"}</b>']), 6)


COMMANDS = [
    Command(('stop',), stop_cmd, '.stop', 'stop every running action', 'Owner and system'),
    Command(('status',), status_cmd, '.status', 'uptime, running actions, AI usage', 'Owner and system'),
    Command(('shutdown',), off_cmd, '.shutdown', 'stop the userbot', 'Owner and system', args=False),
    Command(('restart',), restart_cmd, '.restart', 'restart the userbot', 'Owner and system', args=False),
    Command(('logs',), logs_cmd, '.logs on|off', 'Saved Messages logging', 'Owner and system'),
]
