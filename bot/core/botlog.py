"""Logging for the userbot.

Every log line goes to stdout in one format:  2026-12-27T16:40:12Z INFO bot.quotes.fonts: message

Important events also go to Saved Messages, one blockquote per event:
  - every ERROR (a failed command, a failed render, a crash), and
  - the main events passed with notify=True: start and stop.
Other warnings and info lines stay in stdout only.

Each Saved Messages event is a bold title with the UTC time, then one blockquote of labelled rows
(what happened, the error, the bot line that raised it, the next step), then any repeat notes.
Saved Messages logging is on by default. Set SAVED_LOGS=off to turn it off.
Repeated errors are sent once per 10 minutes with a count, and no more than
MAX_PER_MINUTE messages are sent per minute, so one failing loop cannot flood the chat.
Secrets (keys, session strings, API hash) are removed before anything is sent.
"""
import asyncio
import collections
import html
import logging
import os
import re
import sys
import threading
import time
import traceback

from bot.core import state

FORMAT = '%(asctime)s %(levelname)-7s %(name)s: %(message)s'
DATE_FORMAT = '%Y-%m-%dT%H:%M:%SZ'
DEDUP_SECONDS = 600
MAX_PER_MINUTE = 6
MAX_EVENT_CHARS = 3500      # Telegram allows 4096 characters per message
MAX_MESSAGE_CHARS = 300
MAX_PENDING = 20            # events kept before the Telegram client is ready
SECRET_ENV = re.compile(r'(KEY|SECRET|TOKEN|SESSION|HASH|PASSWORD)', re.I)

# Plain-English explanation and next step for common errors, matched by exception class name.
EXPLAIN = {
    'FloodWaitError': ('Telegram asked the bot to slow down.',
                       'Wait the number of seconds in the error, then try again.'),
    'TimeoutError': ('An outside request took too long.',
                     'Try again in a minute. If it keeps happening, check the network.'),
    'URLError': ('The bot could not reach an outside service.',
                 'Check the internet connection and that the service is online, then try again.'),
    'HTTPError': ('An outside service returned an error.',
                  'The service may be down or the key may be wrong. Check it and try again.'),
    'ChatWriteForbiddenError': ('The account is not allowed to write in that chat.',
                                'Check the account has permission to send messages there.'),
    'ChatAdminRequiredError': ('This action needs admin rights in the chat.',
                               'Give the account admin rights in the chat, then try again.'),
    'UserAdminInvalidError': ('This action cannot be done on an admin.',
                              'Demote the user first, then try again.'),
    'AuthKeyError': ('The Telegram session is no longer valid.',
                     'Run gen_session.py again and update TG_SESSION on the host.'),
    'UnauthorizedError': ('The Telegram session is no longer valid.',
                          'Run gen_session.py again and update TG_SESSION on the host.'),
    'QuotaError': ('The AI quota is used up or every AI key failed.',
                   'Wait for the quota to reset, or add another key with .addkey.'),
    'ConfigError': ('config.json could not be read.',
                    'Fix config.json, or restore config.json.bak, then restart the bot.'),
}
DEFAULT_EXPLAIN = ('An unexpected error happened while the bot ran this task.',
                   'Try the command again. If it keeps happening, check the traceback in the logs.')

LEVEL_ICON = {logging.ERROR: '⚠️', logging.CRITICAL: '🛑'}
DEFAULT_TITLE = {logging.ERROR: 'Userbot error', logging.CRITICAL: 'Userbot stopped'}

# Known secret shapes, removed even when they are not in the environment
SECRET_PATTERNS = [
    re.compile(r'AIza[0-9A-Za-z_\-]{30,}'),          # Google / Gemini keys
    re.compile(r'gsk_[0-9A-Za-z]{20,}'),             # Groq keys
    re.compile(r'sk-[0-9A-Za-z\-_]{20,}'),           # OpenRouter and other sk- keys
    re.compile(r'\b1[A-Za-z0-9+/=]{150,}'),          # Telethon StringSession
    re.compile(r'\b[0-9a-f]{32}\b'),                 # API hash
]

_secrets = set()
_lock = threading.Lock()


def add_secret(value):
    """Register a value (key, session, hash) that must never appear in a Saved Messages event."""
    if value and len(str(value)) >= 6:
        with _lock:
            _secrets.add(str(value))


def _secret_values():
    values = set(_secrets)
    for name, value in os.environ.items():
        if SECRET_ENV.search(name) and len(value) >= 6:
            values.add(value)
    for value in os.environ.get('GEMINI_KEYS', '').replace(',', ' ').split():
        values.add(value.split('=')[-1])
    try:   # keys added with .addkey and the saved API hash live in config.json
        from bot.core import settings
        for keys in (settings.CONFIG.get('keys') or {}).values():
            values.update(str(k) for k in keys)
        values.update(str(k) for k in (settings.CONFIG.get('sources') or {}).values())
        values.add(str(settings.CONFIG.get('primary') or ''))
        values.add(str(settings.CONFIG.get('hash') or ''))
        values.add(str(settings.CONFIG.get('telegraph_token') or ''))
    except Exception:
        pass
    return sorted((v for v in values if len(v) >= 6), key=len, reverse=True)


def redact(text):
    text = str(text)
    for value in _secret_values():
        text = text.replace(value, '[secret]')
    for pattern in SECRET_PATTERNS:
        text = pattern.sub('[secret]', text)
    return text


def _short(text, limit):
    text = ' '.join(redact(text).split())
    return text if len(text) <= limit else text[:limit - 1] + '…'


PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TRACE_FRAMES = 3            # bot frames shown in the call path


def _when(created):
    return time.strftime('%d %b %Y · %H:%M:%S UTC', time.gmtime(created))


def _explain(record):
    exc = record.exc_info[1] if record.exc_info else None
    if exc is not None:
        for cls in type(exc).__mro__:
            if cls.__name__ in EXPLAIN:
                return EXPLAIN[cls.__name__]
        if isinstance(exc, OSError):
            return EXPLAIN['URLError']
        if isinstance(exc, ValueError) and 'Gemini rejected' in str(exc):
            return ('The AI service rejected the request.',
                    'Check the model name in GEMINI_MODELS and the AI settings.')
    return DEFAULT_EXPLAIN


def _frames(record):
    """Traceback frames of the error as (path, line, function). Paths inside the project are relative to it."""
    tb = record.exc_info[2] if record.exc_info else None
    if tb is None:
        return []
    out = []
    for f in traceback.extract_tb(tb):
        path = os.path.abspath(f.filename)
        if path.startswith(PROJECT_ROOT + os.sep):
            shown = os.path.relpath(path, PROJECT_ROOT).replace(os.sep, '/')
        else:   # a library: keep only its folder and file name
            shown = '/'.join(path.split(os.sep)[-2:])
        out.append((shown, f.lineno, f.name, path.startswith(PROJECT_ROOT + os.sep)))
    return out


def _where_rows(record):
    """Where the error happened: the innermost bot line, and the last few bot lines leading to it."""
    frames = _frames(record)
    if not frames:
        return []
    ours = [f for f in frames if f[3]]
    rows = []
    if ours:
        shown, line, func, _ = ours[-1]
        rows.append(('Where', f'{shown}:{line} in {func}()'))
        chain = [f'{s}:{n}' for s, n, _, _ in ours[-TRACE_FRAMES:]]
        if len(chain) > 1:
            rows.append(('Path', ' › '.join(chain)))
    else:   # the error came from a library: say which file raised it
        shown, line, func, _ = frames[-1]
        rows.append(('Where', f'{shown}:{line} in {func}()'))
    return rows


def _key_value(line):
    """'Commands: 84' becomes a bold label and its value, anything else stays plain."""
    if ': ' in line:
        key, value = line.split(': ', 1)
        if key and len(key) <= 24:
            return key, value
    return None, line


def _row(label, value):
    return f'{label}: {value}'


def _error_rows(record):
    rows = []
    task = getattr(record, 'task', None)
    if task:
        rows.append(('Task', _short(task, 40)))
    extra_lines = getattr(record, 'lines', None)
    if extra_lines:
        for line in extra_lines:
            key, value = _key_value(_short(line, 300))
            rows.append((key, value) if key else (None, value))
        return rows
    if record.levelno >= logging.ERROR:
        explanation, next_step = _explain(record)
        rows.append(('What happened', explanation))
        exc = record.exc_info[1] if record.exc_info else None
        if exc is not None:
            rows.append(('Error', f'{type(exc).__name__}: {_short(exc, MAX_MESSAGE_CHARS)}'))
        else:
            rows.append(('Message', _short(record.getMessage(), MAX_MESSAGE_CHARS)))
        rows += _where_rows(record)
        rows.append(('Next step', next_step))
    return rows


def _body(rows):
    return '\n'.join(value if label is None else _row(label, value) for label, value in rows)


def format_event(record, notes=()):
    """One Saved Messages event as a single monospace block, so one tap copies all of it: the title, the time,
    the labelled rows, then any repeat counts and rate-limit notes.

    Errors show what happened, the error, the exact bot line that raised it and the path to it, and the next step."""
    icon = getattr(record, 'icon', None) or LEVEL_ICON.get(record.levelno, '🔔')
    title = getattr(record, 'title', None) or DEFAULT_TITLE.get(record.levelno, 'Userbot event')
    head = f'{icon} {title}\n{_when(record.created)}'
    body = _body(_error_rows(record))
    foot = ''.join(f'\n{n}' for n in notes)
    text = html.escape('\n'.join(filter(None, (head, body))) + foot, False)
    if len(text) > MAX_EVENT_CHARS - 20:
        text = re.sub(r'&[^;\s]{0,10}$', '', text[:MAX_EVENT_CHARS - 20]) + '…'
    return f'<pre>{text}</pre>'


class SavedHandler(logging.Handler):
    """Turns important records into Saved Messages text. Deduplicates and rate-limits them."""

    def __init__(self, enabled=True):
        super().__init__(level=logging.INFO)
        self.enabled = enabled
        self.sender = None        # async callable(text), set once the Telegram client is connected
        self.loop = None
        self.queue = None
        self.pending = collections.deque(maxlen=MAX_PENDING)
        self.seen = {}
        self.sent_times = collections.deque()
        self.suppressed = 0
        self.errors = 0          # errors seen since start, shown by .status
        self._mutex = threading.Lock()

    def wanted(self, record):
        if record.name == 'asyncio':
            text = record.getMessage()
            # Telethon drops an old connection's loop when it reconnects: console only, nothing to act on
            if text.startswith('Task was destroyed but it is pending') and "coro=<Connection._" in text:
                return False
        return bool(getattr(record, 'notify', False)) or record.levelno >= logging.ERROR

    def prepare(self, record, now=None):
        """The text to send for this record, or None when it is a duplicate or over the rate limit."""
        now = time.time() if now is None else now
        task = getattr(record, 'task', '') or record.name
        exc = record.exc_info[1] if record.exc_info else None
        key = (getattr(record, 'title', ''), task, type(exc).__name__ if exc else '',
               _short(record.getMessage(), 120))
        with self._mutex:
            if len(self.seen) > 500:   # forget errors older than the dedupe window
                self.seen = {k: v for k, v in self.seen.items() if now - v['sent'] < DEDUP_SECONDS}
            entry = self.seen.get(key)
            if entry and now - entry['sent'] < DEDUP_SECONDS and not getattr(record, 'notify', False):
                entry['count'] += 1
                return None
            repeats = entry['count'] if entry else 0
            self.sent_times = collections.deque(t for t in self.sent_times if now - t < 60)
            if len(self.sent_times) >= MAX_PER_MINUTE and not getattr(record, 'notify', False):
                self.suppressed += 1
                return None
            self.sent_times.append(now)
            self.seen[key] = {'sent': now, 'count': 0}
            suppressed, self.suppressed = self.suppressed, 0
        notes = []
        if repeats:
            notes.append(f'↻ Same error {repeats} more time(s) in the last {DEDUP_SECONDS // 60} min')
        if suppressed:
            notes.append(f'⏸ {suppressed} other event(s) not sent: rate limit')
        return format_event(record, notes)

    def emit(self, record):
        if record.levelno >= logging.ERROR and self.wanted(record):
            self.errors += 1
        try:
            if not self.enabled or not self.wanted(record):
                return
            text = self.prepare(record)
            if text is None:
                return
            if self.loop is None or self.queue is None:
                self.pending.append(text)
                return
            self.loop.call_soon_threadsafe(self.queue.put_nowait, text)
        except Exception:
            self.handleError(record)

    def attach(self, loop, sender):
        """Called once the client is connected. Starts sending, including anything queued earlier."""
        self.loop, self.sender = loop, sender
        self.queue = asyncio.Queue()
        while self.pending:
            self.queue.put_nowait(self.pending.popleft())
        state.spawn(self._worker())

    async def _worker(self):
        while True:
            text = await self.queue.get()
            try:
                await self.sender(text)
            except Exception as e:
                # Never log from here: that could send back into this handler
                sys.stderr.write(f'Saved Messages send failed: {type(e).__name__}: {_short(e, 200)}\n')

    async def drain(self, timeout=5):
        """Wait until queued events are sent, so a stop event is not lost when the bot shuts down."""
        if self.queue is None:
            return
        deadline = time.time() + timeout
        while not self.queue.empty() and time.time() < deadline:
            await asyncio.sleep(0.1)
        await asyncio.sleep(0.3)


_saved = None


def saved_enabled():
    return os.environ.get('SAVED_LOGS', 'on').strip().lower() not in ('off', '0', 'false', 'no')


def stdout_formatter():
    """Timestamps in UTC, level, logger name, message: 2026-12-27T16:40:12Z INFO bot.quotes.fonts: message"""
    formatter = logging.Formatter(FORMAT, DATE_FORMAT)
    formatter.converter = time.gmtime
    return formatter


def setup():
    """Configure logging once at startup: stdout for everything, plus the Saved Messages handler."""
    global _saved
    root = logging.getLogger()
    if getattr(root, '_userbot_ready', False):
        return _saved
    root.setLevel(logging.INFO)
    stream = logging.StreamHandler(sys.stdout)
    stream.setFormatter(stdout_formatter())
    root.addHandler(stream)
    _saved = SavedHandler(enabled=saved_enabled())
    root.addHandler(_saved)
    logging.getLogger('telethon').setLevel(logging.WARNING)
    root._userbot_ready = True
    return _saved


def handler():
    return _saved


def notify(message, lines=(), icon='🔔', level=logging.INFO):
    """A main event (start or stop): a stdout line and one Saved Messages blockquote."""
    logging.getLogger('bot.main').log(level, message, extra={'notify': True, 'title': message,
                                                             'lines': list(lines), 'icon': icon})
