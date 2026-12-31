"""Ghost mode: `.ghostmode on|off` — private-DM edit & delete logger to Saved Messages.

When enabled, caches recent incoming private DM messages (skipping groups, bots, and your own messages).
Whenever someone edits or deletes a cached DM message, sends a clean formatted alert to Saved Messages ('me').
Files (photos, stickers, voice, video, documents ...) are downloaded when they arrive, because a deleted message
can no longer be fetched, and are sent with the alert. View-once and self-destructing media are not saved.
"""
import asyncio
import html
import logging
import os
import shutil
import tempfile
import time
from collections import OrderedDict
from datetime import datetime

from telethon import events

from bot.commands.registry import Command, Listener
from bot.core import logchat, settings, ui

log = logging.getLogger(__name__)

MAX_CACHE = 4000
MAX_FILE = 20 * 1024 * 1024      # bigger files are only named in the alert
MAX_TOTAL = 200 * 1024 * 1024    # oldest saved files are dropped beyond this
# msg_id -> {'chat_id': int, 'sender_id': int, 'name': str, 'username': str, 'text': str, 'media': str, 'ts': float}
_DM_CACHE = OrderedDict()


def enabled():
    return bool(settings.CONFIG.get('ghostmode', False))


def _media_tag(msg):
    if getattr(msg, 'web_preview', None):
        return ''   # a link preview is not an attachment
    # Order matters: stickers, GIFs and round videos also count as video or document
    for kind in ('sticker', 'gif', 'video_note', 'video', 'voice', 'audio', 'photo', 'document',
                 'contact', 'venue', 'geo', 'poll', 'dice'):
        if getattr(msg, kind, None):
            return {'geo': 'location', 'video_note': 'video note'}.get(kind, kind)
    return 'other media' if getattr(msg, 'media', None) else ''


def _media_id(msg):
    item = getattr(msg, 'photo', None) or getattr(msg, 'document', None)
    return getattr(item, 'id', None)


async def _download(msg, kind):
    """What is needed to send this file again, or None if it is not saved."""
    info = getattr(msg, 'file', None)
    if _media_id(msg) is None or getattr(msg.media, 'ttl_seconds', None) or (getattr(info, 'size', 0) or 0) > MAX_FILE:
        return None
    folder = tempfile.mkdtemp(prefix='ghost-')
    try:
        path = await msg.download_media(file=folder + os.sep)
    except asyncio.CancelledError:
        shutil.rmtree(folder, ignore_errors=True)
        raise
    except Exception:
        log.warning('Ghostmode could not save a file', exc_info=True)
        path = None
    if not path:
        shutil.rmtree(folder, ignore_errors=True)
        return None
    document = getattr(msg, 'document', None)
    return {'path': path, 'size': os.path.getsize(path), 'folder': folder,
            'send': {'attributes': getattr(document, 'attributes', None), 'voice_note': kind == 'voice',
                     'video_note': kind == 'video note', 'force_document': kind == 'document'}}


def _saved(task):
    return task.result() if task and task.done() and not task.cancelled() and not task.exception() else None


def _discard(task):
    """Delete a saved file, or stop the download that would create it."""
    if not task:
        return
    if not task.done():
        task.cancel()
    elif _saved(task):
        shutil.rmtree(_saved(task)['folder'], ignore_errors=True)


def _trim():
    total = 0
    for entry in reversed(list(_DM_CACHE.values())):   # newest first
        saved = _saved(entry.get('file'))
        if saved:
            total += saved['size']
            if total > MAX_TOTAL:
                _discard(entry.pop('file'))


def clear():
    for entry in _DM_CACHE.values():
        _discard(entry.get('file'))
    _DM_CACHE.clear()


def _remember(msg_id, entry):
    _DM_CACHE[msg_id] = entry
    _DM_CACHE.move_to_end(msg_id)
    while len(_DM_CACHE) > MAX_CACHE:
        _discard(_DM_CACHE.popitem(last=False)[1].get('file'))


async def _send_file(task):
    """Send a saved file to Saved Messages. True if it was sent."""
    if not task:
        return False
    try:
        saved = await task
        if not saved:
            return False
        await logchat.send('send_file', saved['path'], **saved['send'])
        return True
    except Exception:
        log.warning('Ghostmode could not send a saved file', exc_info=True)
        return False


def _who_line(entry):
    name = html.escape(entry.get('name') or 'Unknown', False)
    uid = entry.get('sender_id') or entry.get('chat_id')
    mention = f'<a href="tg://user?id={uid}">{name}</a>' if uid else name
    handle = f' (@{html.escape(entry["username"], False)})' if entry.get('username') else ''
    return f'{mention}{handle} · <code>{uid}</code>'


def _fmt_time(ts=None):
    return datetime.fromtimestamp(ts or time.time()).strftime('%d %b %H:%M:%S')


def _safe_body(text, limit=1800):
    t = (text or '').strip()
    if len(t) > limit:
        t = t[:limit - 1].rstrip() + '…'
    return html.escape(t, False)


async def track_dm(ev):
    """Cache incoming private DM messages (skip bots, Telegram 777000, groups, and outgoing)."""
    if not enabled() or not ev.is_private or ev.out:
        return
    try:
        sender = await ev.get_sender()
    except Exception:
        sender = None
    if getattr(sender, 'bot', False) or ev.chat_id == 777000:
        return
    text = ev.raw_text or ''
    media = _media_tag(ev.message)
    if not text and not media:
        return
    task = asyncio.ensure_future(_download(ev.message, media))
    _remember(ev.id, {
        'chat_id': ev.chat_id,
        'sender_id': ev.sender_id or ev.chat_id,
        'name': ui.display_name(sender),
        'username': getattr(sender, 'username', None) or '',
        'text': text,
        'media': media,
        'media_id': _media_id(ev.message),
        'file': task,
        'ts': time.time(),
    })
    await asyncio.wait({task})
    _trim()


async def on_dm_edit(ev):
    """Alert Saved Messages when someone edits a cached private DM message."""
    if not enabled() or not ev.is_private or ev.out:
        return
    old = _DM_CACHE.get(ev.id)
    new_text = ev.raw_text or ''
    if old is None:
        # Still record the new version so future edits/deletes are caught
        await track_dm(ev)
        return
    old_text = old.get('text') or ''
    media_id = _media_id(ev.message)
    replaced = media_id != old.get('media_id')
    if new_text == old_text and not replaced:
        return
    media = _media_tag(ev.message)
    task = asyncio.ensure_future(_download(ev.message, media)) if replaced else old.get('file')
    _remember(ev.id, {**old, 'text': new_text, 'media': media, 'media_id': media_id, 'file': task, 'ts': time.time()})
    lines = [
        f'From: {_who_line(old)}',
        f'When: <i>{_fmt_time()}</i>',
        f'Before:\n<pre>{_safe_body(old_text) or "(empty)"}</pre>',
        f'After:\n<pre>{_safe_body(new_text) or "(empty)"}</pre>',
    ]
    if old.get('media'):
        lines.append(f'Media: <i>{html.escape(old["media"], False)}</i>')
    try:
        await logchat.send('send_message', ui.card('Ghostmode · Edited DM', lines), parse_mode='html', link_preview=False)
    except Exception:
        log.warning('Ghostmode edit alert failed', exc_info=True)
    if replaced:
        await _send_file(old.get('file'))   # the file as it was before
        await _send_file(task)
        _discard(old.get('file'))
        _trim()


async def on_dm_delete(ev):
    """Alert Saved Messages when someone deletes cached private DM message(s)."""
    if not enabled():
        return
    # Only notify for private DM IDs we actually cached
    ids = list(getattr(ev, 'deleted_ids', None) or [])
    for msg_id in ids:
        entry = _DM_CACHE.get(msg_id)
        # A deletion in a channel or supergroup can reuse a DM's message id: leave the cached DM alone
        if not entry or (getattr(ev, 'chat_id', None) and ev.chat_id != entry['chat_id']):
            continue
        del _DM_CACHE[msg_id]
        lines = [
            f'From: {_who_line(entry)}',
            f'Sent: <i>{_fmt_time(entry.get("ts"))}</i> · Deleted: <i>{_fmt_time()}</i>',
        ]
        if entry.get('media'):
            lines.append(f'Media: <i>{html.escape(entry["media"], False)}</i>')
        if entry.get('text'):
            lines.append(f'Message:\n<pre>{_safe_body(entry["text"])}</pre>')
        try:
            await logchat.send('send_message', ui.card('Ghostmode · Deleted DM', lines), parse_mode='html', link_preview=False)
        except Exception:
            log.warning('Ghostmode delete alert failed', exc_info=True)
        await _send_file(entry.get('file'))
        _discard(entry.get('file'))


async def ghostmode_cmd(ev):
    """.ghostmode on | off: log edited and deleted private DM messages to Saved Messages."""
    choice = ui.arg_of(ev).strip().lower()
    if choice in ('on', 'enable', '1', 'true'):
        settings.CONFIG['ghostmode'] = True
        settings.save_cfg(settings.CONFIG)
        return await ui.say(ev, ui.card('Ghostmode on', [
            'Monitoring <b>private DMs only</b>',
            'Alerts go to your log channel (<code>.addlogs</code>), or Saved Messages',
        ]), 6)
    if choice in ('off', 'disable', '0', 'false', 'stop'):
        settings.CONFIG['ghostmode'] = False
        settings.save_cfg(settings.CONFIG)
        clear()
        return await ui.say(ev, ui.card('Ghostmode off', ['Private DM tracking stopped & cache cleared']), 6)
    status = 'on' if enabled() else 'off'
    await ui.say(ev, ui.card('Ghostmode', [
        f'Status: <b>{status}</b>  ·  Cached DMs: <code>{len(_DM_CACHE)}</code>',
        'Use <code>.ghostmode on</code> or <code>.ghostmode off</code>',
    ]), 10)


COMMANDS = [
    Command(('ghostmode',), ghostmode_cmd, '.ghostmode on | off', 'log DM edits & deletes',
            'Chat and admin tools', guide='.ghostmode on', anon=False),
]
LISTENERS = [
    Listener(track_dm, dict(incoming=True), events.NewMessage),
    Listener(on_dm_edit, dict(incoming=True), events.MessageEdited),
    Listener(on_dm_delete, dict(), events.MessageDeleted),
]
