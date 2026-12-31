"""Process helpers: the health endpoint, the error-safe command wrapper, and a clean shutdown."""
import asyncio
import html
import logging
import os
import threading
import time
from http.server import BaseHTTPRequestHandler
from http.server import ThreadingHTTPServer
from telethon.errors import FloodWaitError
from bot.core import botlog, pacing, state, ui

log = logging.getLogger(__name__)
_stopping = []
RESTART = []   # set by .restart: q.py starts the process again after disconnecting
STARTED = time.time()   # process start, for .status
STANDBY = []   # set when the bot should leave Telegram but keep the process alive (see shutdown)
RUNNING = set()   # the task of every command or event handler still working; .stop cancels them


def command_name(ev):
    """The command word only, such as .ban. Arguments are never logged: they can hold API keys."""
    parts = (ev.raw_text or '').split(maxsplit=1)
    return parts[0][:20] if parts else 'sticker or media'


def uptime():
    """Time since this process started, such as '2h 13m' or '45s'."""
    seconds = int(time.time() - STARTED)
    days, seconds = divmod(seconds, 86400)
    hours, seconds = divmod(seconds, 3600)
    minutes, seconds = divmod(seconds, 60)
    if days:
        return f'{days}d {hours}h {minutes}m'
    if hours:
        return f'{hours}h {minutes}m'
    if minutes:
        return f'{minutes}m {seconds}s'
    return f'{seconds}s'


def stand_by():
    """Render restarts a web service whose process exits, so there "stop" means: disconnect from Telegram
    but stay running until Render itself ends the process (the next deploy, restart or sleep)."""
    if os.environ.get('RENDER'):
        STANDBY.append(True)


async def shutdown(reason):
    """Send the stop event to Saved Messages, then disconnect. Only the first call does anything."""
    if _stopping:
        return
    _stopping.append(reason)
    log.info('Userbot stopped: %s', reason)   # the reason also shows in the Render log
    botlog.notify('Userbot stopped', lines=[f'Reason: {reason}', f'Uptime: {uptime()}'], icon='🔴')
    handler = botlog.handler()
    if handler is not None:
        await handler.drain(5)
    await state.client.disconnect()


async def _guarded(handler, ev):
    try:
        await handler(ev)
    except FloodWaitError as e:
        # Safe mode (.flwait safe): say how long Telegram wants us to wait. Other modes keep the generic error.
        if pacing.is_safe():
            try:
                await ui.say(ev, ui.card('Flood wait', [f'Telegram asked to wait {e.seconds} seconds, try again after that']), 15)
                return
            except Exception:
                pass
        _log_failure(ev)
    except Exception as e:
        _log_failure(ev)
        await _show_failure(ev, e)


async def _show_failure(ev, error):
    """Replace your own command with the error, instead of leaving it (or a progress bar) frozen."""
    if not (getattr(ev, 'out', False) and (ev.raw_text or '').startswith('.')):
        return
    reason = botlog.redact(str(error) or type(error).__name__)[:200]
    try:
        await ui.say(ev, ui.card('Failed', [html.escape(reason, False)]), 10)
    except Exception:
        log.warning('Could not show the failure', exc_info=True)


def _log_failure(ev):
    log.error('Command failed', exc_info=True,
              extra={'task': command_name(ev), 'title': 'Userbot error'})


def safe(handler):
    async def run(ev):
        # Deleted-message events have no .out or .fwd_from
        if getattr(ev, 'out', False) and ev.fwd_from:
            return
        # Each handler runs in its own task so .stop can cancel it without touching the update loop
        task = asyncio.ensure_future(_guarded(handler, ev))
        RUNNING.add(task)
        task.add_done_callback(RUNNING.discard)
        try:
            await asyncio.wait({task})
        except asyncio.CancelledError:
            task.cancel()
            raise
    return run


def start_health_server():
    """Tiny HTTP endpoint so Render sees an open port and health checks pass. Always answers 200."""
    class Health(BaseHTTPRequestHandler):
        def do_HEAD(self):   # uptime monitors often use HEAD, which would otherwise answer 501
            self.send_response(200)
            self.send_header('Content-Type', 'text/plain')
            self.end_headers()

        def do_GET(self):
            self.do_HEAD()
            self.wfile.write(b'ok')

        def log_message(self, *args):
            pass

    port = int(os.environ.get('PORT', '10000'))
    server = ThreadingHTTPServer(('0.0.0.0', port), Health)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log.info('Health endpoint on port %d', port)
