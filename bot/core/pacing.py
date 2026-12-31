"""Pacing for the bot's Telegram requests, set with .flwait.

Two layers:
- Writes (sends, edits, deletes, pins) average one per chosen gap. In fast and normal mode a few may go out
  back to back after a quiet moment, so a single command is not held up; safe and custom never burst. Telethon sends every request through
  TelegramClient.__call__, so PacedClient paces them all. Reads that Telethon makes for itself are not paced there.
- Scans (.active, .c charts, .c details, .sum, ...) read many pages. Only in safe mode do they pause between
  pages (scan_wait, members) and a flood wait is answered with the seconds to wait (see system.py).

Mode 'safe' is the only one that turns those scan features on. The other presets and plain numbers keep the
bot's normal behaviour.
"""
import asyncio
import time
from telethon import TelegramClient
from bot.core import settings

PRESETS = {'fast': 0.5, 'normal': 1, 'safe': 3, 'off': 0}   # seconds between the bot's write requests
MODES = ('fast', 'normal', 'safe', 'off', 'custom')          # custom: a number of seconds typed by hand
SCAN_PAUSE_SAFE = 1.0          # seconds between pages of a scan in safe mode (steady, about 100 messages a page)
MEMBER_PAGE = 200              # participants per page, as Telethon fetches them
DEFAULT_GAP = 1.0              # seconds between two write requests in normal mode
BURST = 5                      # one command is bar, 100%, delete, result: writes that may go out back to back in normal and fast mode
READS = ('Get', 'Ping', 'Check', 'Invoke')   # request names that only read or keep the connection alive
# Pieces of a file upload: they post nothing in a chat, and pacing each 512 KB piece made every upload crawl
UPLOADS = ('SaveFilePart', 'SaveBigFilePart', 'UploadMedia')


def gap():
    """Minimum seconds between two of the bot's write requests (.flwait)."""
    return float(settings.CONFIG.get('flwait', DEFAULT_GAP))


def mode():
    """The .flwait mode. Unknown or missing values count as normal."""
    value = settings.CONFIG.get('flwait_mode') or 'normal'
    return value if value in MODES else 'normal'


def is_safe():
    return mode() == 'safe'


def scan_wait():
    """Seconds to wait between pages of a scan (passed as wait_time), or None when scans run at full speed."""
    return SCAN_PAUSE_SAFE if is_safe() else None


async def members(client, chat_id):
    """Every participant of a chat. In safe mode it pauses between pages of participants, because Telethon
    does not offer wait_time for this request."""
    count = 0
    async for user in client.iter_participants(chat_id):
        yield user
        count += 1
        if is_safe() and count % MEMBER_PAGE == 0:
            await asyncio.sleep(SCAN_PAUSE_SAFE)


class PacedClient(TelegramClient):
    """TelegramClient that waits so write requests are at least gap() seconds apart."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._pace_lock = None
        self._pace_next = 0.0   # when the next write is due if writes were evenly spaced

    async def __call__(self, request, *args, **kwargs):
        seconds = gap()
        if seconds <= 0 or type(request).__name__.startswith(READS + UPLOADS):
            return await super().__call__(request, *args, **kwargs)
        if self._pace_lock is None:
            self._pace_lock = asyncio.Lock()
        async with self._pace_lock:
            burst = BURST if mode() in ('fast', 'normal') else 1
            now = time.monotonic()
            due = max(self._pace_next, now)
            wait = due - now - (burst - 1) * seconds
            if wait > 0:
                await asyncio.sleep(wait)
            self._pace_next = due + seconds
        # sent outside the lock: one slow request must not hold up the others
        return await super().__call__(request, *args, **kwargs)
