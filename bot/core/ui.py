"""Shared bot reply helpers: cards, progress bars, targets, and anonymous-admin handling."""
import re
import logging
import html
import math
import time
import asyncio
import unicodedata
from telethon import types
from telethon import utils
from telethon.errors import FloodWaitError
from bot.core import state
from bot.core import markup

log = logging.getLogger(__name__)


def display_name(s):
    if s is None:
        return 'Unknown'
    if getattr(s, 'title', None):
        return s.title
    parts = [getattr(s, 'first_name', None), getattr(s, 'last_name', None)]
    return ' '.join(filter(None, parts)) or getattr(s, 'username', None) or 'Deleted Account'


TITLE_ICONS = {
    'Usage': '💡', 'Failed': '⚠️', 'Ask failed': '⚠️', 'Search failed': '⚠️', 'Quote error': '⚠️',
    'Userbot error': '⚠️', 'Card failed': '⚠️', 'Groups only': '👥', 'Not on yourself': '🙅',
    'Not a person': '🤖', 'No user': '👤', 'User not found': '👤', 'Reply to a message': '↩️',
    'No messages': '📭', 'No messages today': '📭', 'No results': '🔍', 'No joins found': '📭',
    'No stickers': '🏷️', 'No emoji found': '😶', 'No deleted accounts': '✨',
    'Nothing to summarise': '📭', 'Nothing to confirm': '📭', 'Nothing running': '💤',
    'Too many messages': '⚠️', 'Pinned': '📌', 'Unpinned': '📌',
    'Reply to the pinned message': '📌', 'Saved to Saved Messages': '💾', 'Calculator': '🧮',
    'Translation': '🌐', 'Thinking': '🤔', 'Searching': '🔎', 'Counting': '📊', 'Checking': '💤',
    'Reading messages': '📝', 'Drawing chart': '🎨', 'Scanning profile': '🧬', 'Admins': '👮',
    'Group info': '🏠', 'User info': '👤', 'IDs': '🆔', 'AFK on': '💤', 'AFK off': '🌙',
    'Was not AFK': '💤', 'Back': '👋', 'Key status': '🔑', 'Keys sent': '🔑',
    'No Gemini key': '🔑', 'No AI key': '🔑', 'Key saved': '🔑', 'Key deleted': '🗑️',
    'Not deletable': '🔒', 'Key not found': '❓', 'AI keys': '🔑', 'Primary key set': '⭐',
    'Primary key cleared': '⭐', 'Unknown key': '❓', 'Unknown provider': '❓',
    'Unknown source': '❓', 'Source key saved': '🖼', 'No key for provider': '🔑',
    'Tagging stopped': '🛑', 'Already tagging': '🏷️', 'Already running': '⏳',
    'Slow mode': '⏱', 'Locked': '🔒', 'Unlocked': '🔓',
    'Sticker saved': '🏷️', 'Sticker removed': '🏷️', 'Not bound': '🏷️',
    'Admin log': '📋', 'Most active': '📊', 'Messages deleted': '🧹', 'Deleting messages': '🧹',
    'Defaults saved': '✅', 'Sticker added': '📦', 'Stopping': '🛑', 'Stopped': '🛑', 'Unknown command': '❓',
    'Confirm banall': '🔨', 'Confirm unbanall': '♻️', 'Confirm zombies': '🧟', 'Confirm delall': '🧹',
    'Confirm purgeme': '🧹', 'Banall complete': '🔨', 'Unbanall complete': '♻️', 'Zombies removed': '🧟',
    'Delall complete': '🧹', 'Supergroups only': '👥', 'Nothing to do': '✨', 'Purge finished': '🧹',
    'Tagging finished': '🏷️', 'Test': '🧪', 'Question': '❓', 'Summary': '📝', 'Summarising': '📝', 'Transcript': '🎙',
    'Text in image': '🔤', 'User banned': '🔨', 'User unbanned': '✅', 'User muted': '🔇',
    'User unmuted': '🔊', 'User kicked': '👢', 'Ping': '⚡', 'Done': '✅',
    'Ghostmode': '👻', 'Ghostmode on': '👻', 'Ghostmode off': '👻',
    'Ghostmode · Edited DM': '✏️', 'Ghostmode · Deleted DM': '🗑️',
    'Voice failed': '⚠️', 'Command ignored': '🙈', 'Image sources': '🖼', 'Key messages': '💬',
    'Generating image': '🎨', 'Generating video': '🎬', 'Editing image': '🎨', 'Generation failed': '⚠️', 'Upload failed': '⚠️',
    'Invalid URL': '🔗', 'Site blocked the request': '🚫', 'Site not reachable': '🌐',
    'Too large': '⚠️', 'No image found': '🖼', 'Reply to the first message': '↩️',
}


DEFAULT_ICON = '✦'


def heading(title, icon=None):
    """Consistent card heading: single icon + bold small-caps title."""
    if title and unicodedata.category(title[0]).startswith('S'):
        return f'<b>{small(title) if title.isascii() else title}</b>'
    sym = icon if icon is not None else TITLE_ICONS.get(title, DEFAULT_ICON)
    label = small(title) if title.isascii() else title
    return f'<b>{sym} {label}</b>' if sym else f'<b>{label}</b>'


def kv(label, value):
    """Crisp key–value display line for cards."""
    return f'<b>{html.escape(str(label), False)}</b> · {value}'


def card(title, lines=(), note='', expandable=False, code=''):
    """Standard bot reply: small-caps bold title with one emoji, optional copyable code block,
    detail lines inside a blockquote, and optional footer note."""
    out = [heading(title)]
    if code:
        out.append(code_block(code))
    if lines:
        tag = 'blockquote expandable' if expandable else 'blockquote'
        out.append(f'<{tag}>' + '\n'.join(lines) + '</blockquote>')
    if note:
        out.append(note)
    return '\n'.join(out)


def units(text):
    """Length of text in UTF-16 units, which is how Telegram counts characters."""
    return len(text.encode('utf-16-le')) // 2


def visible_length(text):
    """Length Telegram counts for a message: the text with markup removed."""
    return units(html.unescape(re.sub(r'<[^>]+>', '', text)))


def code_block(text):
    """Monospace block that Telegram lets the reader copy in one tap."""
    return f'<pre>{html.escape(text, False)}</pre>'


def mention(uid, name):
    return f'<a href="tg://user?id={uid}">{html.escape(name)}</a>'


def arg_of(ev):
    """The text after the command name, or '' when the command was sent alone."""
    m = ev.pattern_match
    return ((m.group(1) if m and m.re.groups else '') or '').strip()


ANON, ANON_WARNED = {}, [False]


async def anon_titles(chat_id):
    cached = ANON.get(chat_id)
    if cached and time.time() - cached[0] < 60:
        return cached[1], cached[2]
    me = (await state.client.get_me()).id
    mine, others = None, set()
    async for user in state.client.iter_participants(chat_id, filter=types.ChannelParticipantsAdmins):
        part = getattr(user, 'participant', None)
        if not getattr(getattr(part, 'admin_rights', None), 'anonymous', False):
            continue
        rank = getattr(part, 'rank', None) or ''
        if user.id == me:
            mine = rank
        else:
            others.add(rank)
    ANON[chat_id] = (time.time(), mine, others)
    return mine, others


async def is_my_anon(ev):
    if not ev.is_group or ev.fwd_from or ev.sender_id not in (None, ev.chat_id):
        return False
    mine, others = await anon_titles(ev.chat_id)
    title = ev.message.post_author or ''
    if mine is None or title != mine:
        return False
    if title in others:
        if not ANON_WARNED[0]:
            ANON_WARNED[0] = True
            await state.client.send_message('me', card('Command ignored', ['Another anon admin uses your title. Set a unique one']), parse_mode='html')
        return False
    return True


def anon(handler):
    async def run(ev):
        if not await is_my_anon(ev):
            return
        edit, delete, sent = ev.edit, ev.delete, []

        async def edit_or_reply(*args, **kwargs):
            if not sent:
                try:
                    return await edit(*args, **kwargs)
                except Exception:
                    kwargs.pop('link_preview', None)
                    sent.append(await state.client.send_message(ev.chat_id, *args, reply_to=ev.reply_to_msg_id, **kwargs))
                    return sent[0]
            return await sent[0].edit(*args, **kwargs)

        async def delete_any(*args, **kwargs):
            try:
                await (sent[0].delete() if sent else delete())
            except Exception:
                pass

        ev.edit, ev.delete = edit_or_reply, delete_any
        await handler(ev)
    return run


BAR_FULL, BAR_EMPTY = '▰', '▱'
# Typical seconds for each kind of work: the bar fills toward these, and stops at 95% until the work ends.
PROGRESS_SECONDS = {'Thinking': 5, 'Summarising': 9, 'Searching': 6, 'Finding image': 4, 'Making voice': 8, 'Generating image': 8, 'Generating video': 60, 'Editing image': 10,
                    'Drawing chart': 6, 'Counting': 6, 'Scanning profile': 6, 'Downloading': 20, 'Finding GIF': 4,
                    'Translating': 3, 'Summoning': 5, 'Saving': 8, 'Creating Telegraph page': 4, 'Uploading to Catbox': 4, 'Making sticker': 4, 'Adding sticker': 4}
PROGRESS_EDIT = 5.0   # seconds between progress edits
PROGRESS_FIRST_MOVE = 10   # percent shown the moment a task starts
DONE_HOLD = 0.2       # seconds 100% stays visible before the bar is deleted
EDIT_TIMEOUT = 3.0    # longest a bar edit may hold up the result (Telegram can make an edit wait)
PROGRESS_EMOJI = {'Thinking': '🤔', 'Summarising': '📝', 'Searching': '🔎', 'Finding image': '🖼', 'Finding GIF': '🎞',
                  'Making voice': '🎙', 'Generating image': '🎨', 'Editing image': '🖌', 'Generating video': '🎬',
                  'Drawing chart': '📊', 'Counting': '🔢', 'Scanning profile': '🧬', 'Downloading': '📥',
                  'Creating Telegraph page': '📰', 'Uploading to Catbox': '📤', 'Making sticker': '✨',
                  'Adding sticker': '📦', 'Translating': '🌐', 'Summoning': '🔥', 'Saving': '💾', 'Banning': '🔨', 'Unbanning': '🔓', 'Removing': '🧟', 'Deleting': '🗑',
                  'Purging': '🧹', 'Finding your messages': '🔍', 'Tagging': '📣'}


def progress_bar(pct, width=10):
    """A bar filled to pct percent, e.g. 40 -> ▰▰▰▰▱▱▱▱▱▱."""
    filled = int(max(0, min(100, pct)) * width // 100)   # only 100% draws a full bar
    return BAR_FULL * filled + BAR_EMPTY * (width - filled)


def elapsed_text(seconds):
    minutes, seconds = divmod(int(seconds), 60)
    return f'{minutes}m {seconds:02d}s' if minutes else f'{seconds}s'


def progress_text(label, pct, seconds, emoji=''):
    """The progress message: the action in small caps with one emoji, then bar, percent and time taken."""
    emoji = emoji or PROGRESS_EMOJI.get(label, '⏳')
    bar = f'<code>{progress_bar(pct)}</code> <b>{pct}%</b> · {elapsed_text(seconds)}'
    return f'{emoji} <b>{small(label)}</b>\n<blockquote>{bar}</blockquote>'


class Bar:
    """The progress message of one command. It takes over ev.edit and ev.delete, so that whatever a command does
    next removes a finished bar: a result is posted as a new message, never written over the bar. A bar whose work
    failed or stopped is not finished, and the error card replaces it in place."""

    def __init__(self, ev):
        self.ev, self.edit_command, self.delete_command = ev, ev.edit, ev.delete
        self.sent = None          # the current message, once it is no longer the command itself
        self.gone = False         # the command message has been deleted or cannot be edited
        self.label, self.started = '', 0.0
        self.running = False
        self.answered = False     # the work already posted its result
        self.full_at = None       # when 100% was shown
        self.lock = asyncio.Lock()   # one bar request at a time, so none lands after a later one
        self.owned = False        # a with_progress call is redrawing this bar

    @classmethod
    def of(cls, ev):
        bar = getattr(ev, '_bar', None)
        if not isinstance(bar, cls):
            bar = cls(ev)
            ev._bar, ev.edit, ev.delete = bar, bar.result, bar.remove
        return bar

    def start(self, label):
        if self.answered:         # the last message is a result: never draw over it
            self.sent, self.gone = None, True
        self.label, self.started = label, time.monotonic()
        self.running, self.answered, self.full_at = True, False, None

    async def draw(self, pct, label='', emoji=''):
        async with self.lock:
            if pct < 100 and not self.running:
                return            # finished while this edit was waiting its turn
            await self._draw(pct, label, emoji)

    async def _draw(self, pct, label, emoji):
        plain, entities = markup.parse(progress_text(label or self.label, pct, time.monotonic() - self.started, emoji))
        kwargs = dict(formatting_entities=entities, link_preview=False)
        try:
            if self.sent:
                await self.sent.edit(plain, **kwargs)
                return
            if not self.gone:
                try:
                    await self.edit_command(plain, **kwargs)
                    return
                except FloodWaitError:
                    raise
                except Exception as e:
                    if 'NotModified' in type(e).__name__:
                        return
                    self.gone = True
            self.sent = await state.client.send_message(self.ev.chat_id, plain, **kwargs)
        except Exception:
            pass    # a missed progress edit must never stop the work

    async def complete(self):
        self.running = False      # first, so no older percentage is drawn after 100%
        try:
            await asyncio.wait_for(self.draw(100), EDIT_TIMEOUT)
        except asyncio.TimeoutError:
            log.debug('The final progress edit was skipped')
        self.full_at = time.monotonic()

    def fail(self):
        """The work did not finish: never show 100%, and let the next edit replace the bar."""
        self.running, self.full_at = False, None

    async def _drop(self):
        async with self.lock:
            await self._delete_bar()

    async def _delete_bar(self):
        if self.full_at is not None:
            await asyncio.sleep(max(0, self.full_at + DONE_HOLD - time.monotonic()))
            self.full_at = None
        try:
            if self.sent:
                await self.sent.delete()
                self.sent = None
            elif not self.gone:
                await self.delete_command()
                self.gone = True
        except Exception:
            pass

    async def result(self, *args, **kwargs):
        """Stands in for ev.edit."""
        if self.running:          # posted from inside the work: it has succeeded
            await self.complete()
        self.answered = True
        if self.full_at is not None:
            await self._drop()
        elif self.sent:
            return await self.sent.edit(*args, **kwargs)
        elif not self.gone:
            return await self.edit_command(*args, **kwargs)
        self.sent = await state.client.send_message(self.ev.chat_id, *args, reply_to=getattr(self.ev, 'reply_to_msg_id', None), **kwargs)
        return self.sent

    async def remove(self, *args, **kwargs):
        """Stands in for ev.delete. A command calls it just before it posts a result itself."""
        if self.running:
            await self.complete()
            self.answered = True
        await self._drop()


def estimate_pct(seconds, expected):
    """Percent for a task that usually takes `expected` seconds. It rises steadily to 80, then ever more slowly
    toward 99, so a slow task keeps moving instead of stopping at one number."""
    part = seconds / expected
    pct = 100 * part if part <= 0.8 else 99 - 19 * math.exp(0.8 - part)
    return max(PROGRESS_FIRST_MOVE, min(99, int(pct)))


async def _redraw(bar, finished):
    """Draw the bar at once, then every PROGRESS_EDIT seconds until `finished` is set."""
    await bar.draw(PROGRESS_FIRST_MOVE)
    while not finished.is_set():
        try:
            await asyncio.wait_for(finished.wait(), PROGRESS_EDIT)
        except asyncio.TimeoutError:
            if bar.running:
                expected = PROGRESS_SECONDS.get(bar.label, 6)
                await bar.draw(estimate_pct(time.monotonic() - bar.started, expected))


async def _stop_redraw(timer, finished):
    """End the redraw task, giving an edit already on its way a moment to land."""
    finished.set()
    done, _ = await asyncio.wait({timer}, timeout=EDIT_TIMEOUT)
    if not done:
        timer.cancel()
        await asyncio.wait({timer})


async def with_progress(ev, label, work):
    """Run work behind a progress bar and return its result, or raise its error.

    The work starts at the same moment as the bar. The moment it succeeds the bar shows 100% and is deleted, so
    whatever the caller sends next comes after it. Work that sends its own result calls ev.delete() just before.
    A call made from inside the work of another one only renames that bar: one command, one bar."""
    bar = Bar.of(ev)
    if bar.owned:
        if bar.running:
            bar.label = label
        else:                     # an earlier stage failed, or its bar was removed for a send that failed
            started = bar.started
            bar.start(label)
            bar.started = started
        state.spawn(bar.draw(estimate_pct(time.monotonic() - bar.started, PROGRESS_SECONDS.get(label, 6))))
        try:
            return await work
        except Exception:
            bar.fail()            # so an error card never follows a false 100%
            raise
    bar.start(label)
    bar.owned = True
    finished = asyncio.Event()
    timer = asyncio.ensure_future(_redraw(bar, finished))
    task = asyncio.ensure_future(work)
    try:
        await asyncio.wait({task})
        await _stop_redraw(timer, finished)
        result = task.result()
        if not bar.answered:      # otherwise the message on screen is the result: keep it
            await bar.remove()
        return result
    except asyncio.CancelledError:
        # .stop: stop the worker too, and show the card as stopped instead of frozen
        task.cancel()
        timer.cancel()
        await asyncio.wait({task, timer})
        answered = bar.answered
        bar.fail()
        if not answered:
            try:
                await ev.edit(card('Stopped', ['Cancelled with .stop']), parse_mode='html', link_preview=False)
            except Exception:
                pass
        raise
    except Exception:
        bar.fail()
        raise
    finally:
        bar.owned = False


async def say(ev, text, seconds=0, preview=False):
    """Show text in place of the command. If the command message can no longer be edited (for example it was
    deleted while the command ran), the text is posted as a new message instead."""
    plain, entities = markup.parse(text)   # spoilers (<sp>) are entities, not HTML
    target = ev
    try:
        await ev.edit(plain, formatting_entities=entities, link_preview=preview)
    except Exception:
        target = await state.client.send_message(ev.chat_id, plain, formatting_entities=entities, link_preview=preview)
    if not seconds:
        return
    try:
        await asyncio.sleep(seconds)
    except asyncio.CancelledError:   # .stop must not leave a temporary card behind
        try:
            await target.delete()
        except Exception:
            pass
        raise
    try:
        await target.delete()
    except Exception:
        pass


async def target(ev):
    words = arg_of(ev).split()
    reply = await ev.get_reply_message()
    who = None
    if words and (words[0].startswith('@') or re.fullmatch(r'\d{5,}', words[0])):
        first = words.pop(0)
        who = first if first.startswith('@') else int(first)
    elif reply:
        who = reply.sender_id
    if who is None:
        await say(ev, card('No user', ['Reply to their message, or add <code>@username</code>']), 5)
        return None
    try:
        if reply and who == reply.sender_id:
            entity = await reply.get_sender()
        else:
            entity = await state.client.get_entity(who)
        uid = utils.get_peer_id(entity)
    except Exception:
        await say(ev, card('User not found'), 5)
        return None
    return entity, uid, display_name(entity), ' '.join(words)


async def group_only(ev):
    if ev.is_private:
        await say(ev, card('Groups only'), 4)
        return False
    return True


SMALL = str.maketrans('abcdefghijklmnopqrstuvwxyz', 'ᴀʙᴄᴅᴇꜰɢʜɪᴊᴋʟᴍɴᴏᴘǫʀꜱᴛᴜᴠᴡxʏᴢ')


def small(text):
    """Small caps for plain text; HTML tags and entities are left alone."""
    parts = re.split(r'(<[^>]+>|&#?\w+;)', text)
    parts[::2] = [part.lower().translate(SMALL) for part in parts[::2]]
    return ''.join(parts)
