"""The .q and .qset commands."""
import re
import shutil
import asyncio
import html
import logging
import tempfile
from types import SimpleNamespace
from PIL import Image
from telethon import types
from bot.core import pacing
from bot.core.quoted import excerpt
from bot.quotes import layout
from bot.core import settings, state, ui
from bot.commands.registry import Command
from bot.media import convert, stickers

log = logging.getLogger(__name__)


async def set_cmd(ev):
    """.qset dark: save the default theme for new quotes."""
    saved = []
    for a in (ev.pattern_match.group(1) or '').lower().split():
        if a in layout.THEMES:
            settings.CONFIG['theme'] = a
            saved.append(f'theme: {a}')
    if saved:
        settings.save_cfg(settings.CONFIG)
        return await ui.say(ev, ui.card('Defaults saved', saved), 4)
    await ui.say(ev, ui.card('Usage', ['<code>.qset dark</code>', 'Use a theme name']), 6)


def parse(args):
    theme = settings.CONFIG.get('theme', settings.DEFAULT_THEME)
    o = {'n': 1, 'style': 0, 'reply': False,
         'colors': layout.THEMES.get(theme, layout.THEMES[settings.DEFAULT_THEME])}
    o.update(user=None, same=False)
    for a in args.lower().split():
        a = a.strip('()[],')
        if re.fullmatch(r'-?\d{5,}', a):
            o['user'] = int(a)
        elif a.startswith('@') and len(a) > 1:
            o['user'] = a
        elif a == 'u':
            o['same'] = True
        elif a.isdecimal():
            o['n'] = max(1, min(int(a[:4]), settings.MAX_MSGS))
        elif a == 'b':
            o['style'] |= settings.B
        elif a == 'i':
            o['style'] |= settings.I
        elif a == 'r':
            o['reply'] = True
        elif a == 'l':
            o['colors'] = layout.THEMES['light']
        elif a in layout.THEMES:
            o['colors'] = layout.THEMES[a]
        elif re.fullmatch(r'#[0-9a-f]{6}', a):
            o['colors'] = (tuple(int(a[k:k + 2], 16) for k in (1, 3, 5)),)
    return o


async def collect(ev, rep, o):
    uid = o['user']
    if isinstance(uid, str):
        uid = await state.client.get_peer_id(uid)
    if uid is None and o['same'] and rep:
        uid = rep.sender_id
    if uid is None and o['n'] == 1:
        return [rep] if rep else []
    if uid is None and not rep:
        return []
    where = {'offset_id': rep.id - 1, 'reverse': True} if rep else {}
    msgs = []
    async for m in state.client.iter_messages(ev.chat_id, limit=2000 if uid else o['n'] + 20, wait_time=pacing.scan_wait(), **where):
        if m.id == ev.id or m.action or (uid and m.sender_id != uid):
            continue
        msgs.append(m)
        if len(msgs) >= o['n']:
            break
    return msgs if rep else msgs[::-1]


FLAG = re.compile(r'\d+|-\d{5,}|[biurl]|#[0-9a-f]{6}|' + '|'.join(layout.THEMES))


def parse_custom(args):
    """('@name' or ID, text) for '.q @name some words', else None. Only flags after the name is a normal quote."""
    m = re.fullmatch(r'(?s)\s*(@\w{3,}|-?\d{5,})\s+(.*\S)\s*', args)
    if not m or all(FLAG.fullmatch(w.strip('()[],')) for w in m[2].lower().split()):
        return None
    who = m[1] if m[1].startswith('@') else int(m[1])
    return who, m[2]


async def made_up(ev, who, text):
    """A stand-in message carrying the typed words under that person's name and picture, or None."""
    try:
        person = await state.client.get_entity(who)
    except Exception:
        return None
    if isinstance(person, (types.Channel, types.Chat)) or getattr(person, 'deleted', False):
        return None

    async def get_sender():
        return person
    return SimpleNamespace(id=ev.reply_to_msg_id, message=text[:1000], entities=None, get_sender=get_sender,
                           fwd_from=None, media=None, photo=None, document=None, sticker=None, is_reply=False,
                           made_up=True)


def stack(parts):
    """Stack rendered messages into one canvas. Returns the canvas, the animated overlays, and the size."""
    edge = 10 * settings.S
    W = max(c.width for c, _ in parts) + 2 * edge
    H = sum(c.height for c, _ in parts) + settings.G * (len(parts) - 1) + 2 * edge
    canvas = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    y, videos = edge, []
    for cv, ov in parts:
        canvas.alpha_composite(cv, (edge, y))
        videos += [(vx + edge, y + vy, w, h, p, s) for vx, vy, w, h, p, s in ov]
        y += cv.height + settings.G
    return canvas, videos, W, H


async def quote(ev):
    args = ev.pattern_match.group(1) or ''
    custom = parse_custom(args)
    o = parse('' if custom else args)
    rep = None if custom else await ev.get_reply_message()
    tmp = tempfile.mkdtemp()
    try:
        if custom:
            fake = await made_up(ev, *custom)
            if not fake:
                return await ui.say(ev, ui.card('User not found', [
                    'Check the username or ID. An ID works only for people this account has seen']), 8)
            msgs = [fake]
        else:
            msgs = await collect(ev, rep, o)   # before the progress bar, which may be a new message
        if not msgs:
            return await ui.say(ev, ui.card('No messages', ['Reply to a message, or use <code>.q USERID 4</code>']), 8)
        # "Quote Selected Part": only the words the user selected are quoted, not the whole message
        msgs = [excerpt(m, ev) if rep and m.id == rep.id else m for m in msgs]
        sticker = await ui.with_progress(ev, 'Making sticker', _make(ev, rep or msgs[0], msgs, o, tmp))
        stickers.autopack(ev.chat_id, sticker, '💬', 'q')
    except Exception as e:
        log.error('Quote failed', exc_info=True, extra={'task': '.q', 'title': 'Quote error'})
        await ui.say(ev, ui.card('Quote error', [html.escape(str(e)[:250], False)]), 10)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


async def _make(ev, rep, msgs, o, tmp):
    """Draw the quote, post it as a sticker, and return the sticker."""
    async with state.SLOTS:
        parts = [await layout.render(m, o, tmp) for m in msgs]
        canvas, videos, W, H = await asyncio.to_thread(stack, parts)

        k = 512 / max(W, H)
        nw, nh = convert.fit(W, H, even=True)
        canvas = await asyncio.to_thread(canvas.resize, (nw, nh), Image.LANCZOS)
        sticker = None
        if videos:
            videos = [(int(vx * k), int(vy * k), max(2, int(w * k)), max(2, int(h * k)), p, s)
                      for vx, vy, w, h, p, s in videos]
            png, out = tmp + '/base.png', tmp + '/quote.webm'
            await asyncio.to_thread(canvas.save, png, compress_level=1)
            if await layout.make_webm(png, videos, out):
                with open(out, 'rb') as f:
                    sticker = convert.Sticker(f.read(), nw, nh, video=True)
        if sticker is None:
            sticker = await asyncio.to_thread(convert.encode_webp, canvas)
        await ev.delete()
        await stickers.send(ev.chat_id, sticker, '💬', reply_to=rep.id)
        return sticker


COMMANDS = [
    Command(('q',), quote, '.q [n] [flags]  ·  .q @user|id text', 'quote messages, or quote custom text as a user', 'Stickers'),
    Command(('qset',), set_cmd, '.qset dark', 'save the default quote theme', 'Stickers'),
]
