""".dl and .song: fetch media in the background and post it in the chat where the command was typed.

Nothing shown or logged here may name the upstream service: errors are always the same generic text.
"""
import asyncio
import html
import logging
import os
import re
import tempfile
import time
import urllib.parse

from telethon import types
from telethon.errors import FloodWaitError

from bot.commands.registry import Command
from bot.core import markup, state, ui

log = logging.getLogger(__name__)

SOURCE = 'SkyBeatzBot'
TIMEOUT = 180   # seconds to wait for the media
QUIET = 5       # seconds without a new file before a multi-file post counts as complete
POLL = 1
FAILED = 'Download failed. Please try again.'
PRIVATE = 'This content is private or unavailable.'
SLOW = 'The download timed out. Please try again.'
UNSUPPORTED = 'Supported: Instagram, YouTube, Facebook, X, TikTok and Snapchat links.'
PLATFORMS = {   # command to send: the domains it covers (subdomains included)
    'ig': ('instagram.com', 'instagr.am'), 'yt': ('youtube.com', 'youtu.be', 'youtube-nocookie.com'),
    'fb': ('facebook.com', 'fb.watch', 'fb.com'), 'x': ('twitter.com', 'x.com'), 'tt': ('tiktok.com',),
    'snap': ('snapchat.com',),
}
SINGLE = ('yt', 'song')   # these answer with exactly one video or audio file
SCRUB = re.compile(r'(?i)(?:https?://)?(?:t\.me/|@)?sky[\s_.-]*beatz(?:[\s_.-]*bot)?|@\w+|(?:https?://)?t\.me/\S+')
LOCK = asyncio.Lock()   # one request at a time, so a reply cannot be matched to the wrong command


def clean(text, default=''):
    return SCRUB.sub('', text or '').strip(' -_|()[]·') or default


class Refused(Exception):
    """The download cannot succeed. The message is safe to show."""


def detect(text):
    """(command, link) for the first link or bare address in the text. Command is None when unsupported."""
    for word in (text or '').split():
        word = word.strip('<>()[]"\'.,')
        url = word if '://' in word else 'https://' + word
        try:
            parts = urllib.parse.urlsplit(url)
            host = (parts.hostname or '').rstrip('.')
        except ValueError:
            continue
        if parts.scheme.lower() not in ('http', 'https') or '.' not in host:
            continue
        for command, domains in PLATFORMS.items():
            if any(host == d or host.endswith('.' + d) for d in domains):
                return command, url
        return None, url
    return None, ''


def _refusal(msg):
    """Why a text reply means no file is coming, or None for progress notes and menus."""
    if msg.out or msg.media or msg.buttons:
        return None
    text = msg.raw_text or ''
    if re.search(r'(?i)\b(private|unavailable|age.restricted|login required)\b', text):
        return PRIVATE
    if re.search(r'(?i)\b(failed|error|not found|invalid|unsupported|unable to|could ?n[o\'’]t|too (large|big|long))\b|❌', text):
        return FAILED
    return None


def _is_media(msg, kind):
    if msg.out or msg.sticker:
        return False
    if msg.photo and not msg.web_preview:
        return kind not in SINGLE and not msg.buttons   # a photo with buttons is a menu, not the result
    if not msg.document or msg.web_preview:
        return False
    return kind not in SINGLE or not msg.gif


async def _wait_for_media(sent, kind):
    end = time.monotonic() + TIMEOUT
    found, changed = {}, 0
    while time.monotonic() < end:
        await asyncio.sleep(POLL)
        refused = None
        for msg in await state.client.get_messages(SOURCE, min_id=sent.id, limit=20):
            refused = refused or _refusal(msg)
            if msg.id not in found and _is_media(msg, kind):
                found[msg.id] = msg
                changed = time.monotonic()
        if refused and not found:
            raise Refused(refused)
        if found and (kind in SINGLE or time.monotonic() - changed >= QUIET):
            return [found[i] for i in sorted(found)]
    raise TimeoutError


def _attributes(msg, name):
    attrs = [types.DocumentAttributeFilename(name)]
    for attr in msg.document.attributes:
        if isinstance(attr, types.DocumentAttributeAudio):
            attrs.append(types.DocumentAttributeAudio(
                duration=attr.duration, voice=attr.voice, title=clean(attr.title, 'Audio'),
                performer=clean(attr.performer)))
        elif isinstance(attr, types.DocumentAttributeVideo):
            attrs.append(types.DocumentAttributeVideo(
                duration=attr.duration, w=attr.w, h=attr.h, supports_streaming=True))
    return attrs


URL = re.compile(r'https?://[^\s<>"\']+')


def _link(media, query):
    """The page the media came from: the link typed, else one the reply carries. Never a Telegram link."""
    urls = URL.findall(query)
    for msg in media:
        urls += URL.findall(msg.raw_text or '')
        urls += [e.url for e in msg.entities or [] if getattr(e, 'url', None)]
        urls += [b.url for row in msg.buttons or [] for b in row if getattr(b, 'url', None)]
    return next((u for u in urls if not re.match(r'(?i)https?://(?:www\.)?(?:t|telegram)\.(?:me|dog)/', u)
                 and not SCRUB.fullmatch(u) and 'skybeatz' not in u.lower()), '')


_DOWNLOADED_FROM = re.compile(r'(?i)\b(?:downloaded|fetched|saved|via)\s+from\b.*$|\bsource\s*:\s*.*$')


def _title(msg):
    lines = (msg.raw_text or '').splitlines() + [msg.file.title or '', os.path.splitext(msg.file.name or '')[0]]
    for line in lines:
        line = _DOWNLOADED_FROM.sub('', line)
        line = clean(re.sub(r'(?i)^\W*(?:title|name)\s*[:\-]\s*', '', URL.sub('', line).strip()))
        if re.search(r'\w', line):
            return line[:200]
    return 'Media'


def _caption(media, query):
    """Clean, compact caption with the original source URL embedded directly in the clickable title.
    Never sends a separate 'Downloaded from [source]' message."""
    title, url = html.escape(_title(media[0]), False), _link(media, query)
    if url:
        title = f'<a href="{html.escape(url)}">{title}</a>'
    return markup.parse(f'<blockquote><b>{title}</b></blockquote>')


async def _relay(ev, msg, folder, caption):
    """Re-send the file Telegram already holds (no forward header). Download only if that is not possible."""
    text, entities = caption
    send = dict(caption=text, formatting_entities=entities, reply_to=ev.reply_to_msg_id)
    try:
        return await state.client.send_file(ev.chat_id, msg.media, **send)
    except Exception:
        log.warning('Direct copy failed, uploading instead')
    if msg.photo:
        name, extra = 'photo.jpg', {}
    else:
        ext = re.sub(r'[^.\w]', '', msg.file.ext or '')
        name = clean(os.path.splitext(msg.file.name or '')[0], clean(msg.file.title, 'media'))
        name = re.sub(r'[\\/:*?"<>|\x00]', '', name)[:80] + ext
        extra = {'attributes': _attributes(msg, name), 'mime_type': msg.document.mime_type,
                 'voice_note': bool(msg.voice)}
    path = await state.client.download_media(msg, file=os.path.join(folder, f'{msg.id}-{name}'))
    if msg.video:
        extra['thumb'] = await state.client.download_media(
            msg, file=os.path.join(folder, f'{msg.id}-thumb.jpg'), thumb=-1)
    await state.client.send_file(ev.chat_id, path, **send, **extra)


async def _tidy(sent):
    """Mark the private exchange read, then remove it."""
    try:
        replies = await state.client.get_messages(SOURCE, min_id=sent.id, limit=30)
        await state.client.send_read_acknowledge(SOURCE, max_id=max([sent.id] + [m.id for m in replies]))
        await state.client.delete_messages(SOURCE, [sent.id] + [m.id for m in replies])
    except Exception:
        log.warning('Cleanup after a download failed')


async def _fetch(ev, kind, query):
    async def job():
        sent = None
        async with LOCK:   # requests wait their turn here
            try:
                sent = await state.client.send_message(SOURCE, f'/{kind} {query}')
                media = await _wait_for_media(sent, kind)
                with tempfile.TemporaryDirectory() as folder:
                    caption = _caption(media, query)
                    await ev.delete()   # the progress bar goes before the files arrive
                    for n, msg in enumerate(media):
                        await _relay(ev, msg, folder, caption if n == 0 else ('', []))
            finally:
                if sent:
                    await _tidy(sent)

    try:
        await ui.with_progress(ev, 'Downloading', job())
    except Refused as e:
        await ui.say(ev, ui.card('Failed', [str(e)]), 8)
    except TimeoutError:
        await ui.say(ev, ui.card('Failed', [SLOW]), 8)
    except FloodWaitError as e:
        await ui.say(ev, ui.card('Failed', [f'Rate limited. Try again in {e.seconds}s.']), 8)
    except Exception:
        # no exception details: they can name the upstream chat
        log.warning('Media download failed')
        await ui.say(ev, ui.card('Failed', [FAILED]), 8)


async def _query(ev):
    """The words after the command, else the replied message's text and hidden links."""
    query = ui.arg_of(ev)
    if query:
        return query
    reply = await ev.get_reply_message()
    if not reply:
        return ''
    hidden = [e.url for e in getattr(reply, 'entities', None) or [] if getattr(e, 'url', None)]
    return ' '.join([(reply.raw_text or '').strip(), *hidden]).strip()


async def dl_cmd(ev):
    command, url = detect(await _query(ev))
    if not url:
        return await ui.say(ev, ui.card('Usage', ['<code>.dl link</code>', UNSUPPORTED]), 8)
    if not command:
        return await ui.say(ev, ui.card('Failed', [UNSUPPORTED]), 8)
    await _fetch(ev, command, url)


async def song_cmd(ev):
    query = await _query(ev)
    if not query:
        return await ui.say(ev, ui.card('Usage', ['<code>.song query or link</code>']), 6)
    await _fetch(ev, 'song', query)


COMMANDS = [
    Command(('dl',), dl_cmd, '.dl link', 'download from Instagram, YouTube, Facebook, X, TikTok or Snapchat',
            'Utilities', guide='.dl https://youtu.be/ID', anon=False),
    Command(('song',), song_cmd, '.song query or link', 'download a song', 'Utilities', guide='.song Kesariya', anon=False),
]
