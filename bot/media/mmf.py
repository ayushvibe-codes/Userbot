"""Meme-ify command: `.mmf [l|m|h] [#colour] <text>`.

Overlays all-caps Impact font (white with a black outline by default, or another colour) onto replied photos, static stickers,
GIFs, videos, or `.webm` video stickers. Supports:
- `l` : bottom (default)
- `m` : middle
- `h` : top
- `#white` (default), `#black`, `#red`, `#yellow`, `#green`, `#blue`, `#cyan`, `#pink`, `#orange`, `#purple`
- `;` : top / bottom split captions (e.g. `.mmf TOP TEXT ; BOTTOM TEXT`)

The result is always a sticker: WEBP for a still picture, WEBM for a GIF, video or video sticker.
It is added to the saved pack only when `.autopack` covers .mmf.
"""
import asyncio
import html
import logging
import os
import re
import unicodedata
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFont

from bot.commands.registry import Command
from bot.core import settings, state, ui
from bot.media import convert, stickers
from bot.quotes import artwork, bidi, fonts, textlayout

log = logging.getLogger(__name__)

IMPACT_PATHS = (
    '/usr/share/fonts/truetype/msttcorefonts/Impact.ttf',
    '/usr/share/fonts/truetype/msttcorefonts/impact.ttf',
    '/usr/share/fonts/truetype/impact/Impact.ttf',
    '/usr/local/share/fonts/Impact.ttf',
    '/usr/share/fonts/TTF/Impact.TTF',
    '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
    '/usr/share/fonts/dejavu/DejaVuSans-Bold.ttf',
)


@lru_cache(None)
def _impact_font_path():
    for path in IMPACT_PATHS:
        if os.path.exists(path):
            return path
    return fonts.face(1)


# Written with # so that ordinary words in a caption ('red flag') are never taken for a colour
_BLACK, _WHITE = (0, 0, 0, 255), (255, 255, 255, 255)
COLORS = {'#white': (_WHITE, _BLACK), '#black': (_BLACK, _WHITE)}   # (text, outline)
for _name, _rgb, _outline in (
        ('red', (255, 45, 45), _BLACK), ('yellow', (255, 225, 0), _BLACK), ('green', (50, 215, 75), _BLACK),
        ('blue', (30, 90, 255), _WHITE), ('cyan', (0, 225, 255), _BLACK), ('pink', (255, 90, 180), _BLACK),
        ('orange', (255, 145, 0), _BLACK), ('purple', (150, 60, 220), _WHITE)):
    COLORS['#' + _name] = ((*_rgb, 255), _outline)


def parse_args(arg):
    """Parse '[l|m|h] [#colour] <text>' into (pos, top_text, bottom_text, color). The two options come in any order.
    pos is 'l' (bottom, default), 'm' (middle), or 'h' (top). color is a key of COLORS ('#white' is the default)."""
    text = (arg or '').strip()
    pos = color = None
    while True:
        parts = text.split(None, 1)
        if len(parts) != 2:
            break
        flag = parts[0].lower()
        if flag in ('l', 'm', 'h') and pos is None:
            pos = flag
        elif flag in COLORS and color is None:
            color = flag
        else:
            break
        text = parts[1].strip()
    if not text:
        return None
    pos, color = pos or 'l', color or '#white'
    if ';' in text:
        top, bottom = (p.strip().upper() for p in text.split(';', 1))
        return pos, top, bottom, color
    clean = text.upper()
    if pos in ('h', 'm'):
        return pos, clean, '', color
    return pos, '', clean, color


@lru_cache(maxsize=256)
def _font(path, size):
    try:
        return ImageFont.truetype(path, size) if path else ImageFont.load_default(size)
    except OSError:
        return ImageFont.load_default(size)


def _runs(text):
    """Split text into [kind, value, font path] runs: 'e' is an emoji picture, 't' is text one font can draw.
    Impact is used where it can; other characters (Hindi, symbols, other scripts) use the quote fonts."""
    main, runs = _impact_font_path(), []
    for kind, val, _ in textlayout.tokens(text):
        if kind != 't':
            runs.append(['e', val, None])
            continue
        prev = runs[-1] if runs and runs[-1][0] == 't' else None
        joins = unicodedata.category(val).startswith('M') or val in '\u200c\u200d'
        if joins and prev and (val in '\u200c\u200d' or fonts.has(prev[2], val)):
            prev[1] += val
            continue
        if fonts.has(main, val):
            path = main
        else:
            val, _, path = fonts.pick(val, settings.B)
        if not val:
            continue
        if prev and prev[2] == path:
            prev[1] += val
        else:
            runs.append(['t', val, path])
    return bidi.visual(runs, bidi.strong(text) or 'L')


def _width(text, size):
    return sum(size if kind == 'e' else _font(path, size).getlength(val) for kind, val, path in _runs(text))


def _wrap_text(text, size, max_width):
    """Wrap to the width, keeping the typed line breaks, blank lines and spacing."""
    lines = []
    for typed in text.split('\n'):
        cur = ''
        for gap, word in re.findall(r'(\s*)(\S+)', typed):
            trial = cur + gap + word
            if not cur or _width(trial, size) <= max_width:
                cur = trial
            else:
                lines.append(cur)
                cur = word
        lines.append(cur)
    return lines


def _fit_size(text, max_width, max_height):
    """Pick the largest readable font size that fits cleanly inside the box."""
    base = max(18, int(min(max_width, max_height * 4) * 0.13))
    for size in range(base, 13, -2):
        lines = _wrap_text(text, size, max_width)
        if len(lines) * int(size * 1.12) <= max_height and all(_width(x, size) <= max_width for x in lines):
            return lines, size
    return _wrap_text(text, 14, max_width), 14


def _draw_line(img, draw, line, y, size, stroke, color):
    """Draw one centred line of text and emoji."""
    x = (img.width - _width(line, size)) / 2
    baseline = y + _font(_impact_font_path(), size).getmetrics()[0]
    for kind, val, path in _runs(line):
        if kind == 'e':
            try:
                with Image.open(artwork.emoji_path(val)) as source:
                    picture = source.convert('RGBA').resize((size, size), Image.Resampling.LANCZOS)
                img.alpha_composite(picture, (max(0, int(x)), max(0, int(baseline - size * 0.88))))
            except OSError:
                log.warning('No picture for emoji %r, so it is left out', val)
            x += size
        else:
            font = _font(path, size)
            draw.text((x, baseline), val, font=font, anchor='ls', fill=COLORS[color][0],
                      stroke_width=stroke, stroke_fill=COLORS[color][1])
            x += font.getlength(val)


def _draw_caption_block(img, text, pos, color):
    """Render one all-caps Impact block with a thick outline in the opposite color."""
    if not text:
        return
    w, h = img.size
    draw = ImageDraw.Draw(img)
    pad_x = max(10, int(w * 0.04))
    pad_y = max(10, int(h * 0.04))
    max_w = max(40, w - 2 * pad_x)
    max_h = max(40, int(h * 0.42))
    lines, size = _fit_size(text, max_w, max_h)
    stroke = max(2, int(size * 0.11))
    line_h = int(size * 1.14)
    total_h = len(lines) * line_h

    if pos == 'h':
        y = pad_y
    elif pos == 'm':
        y = (h - total_h) // 2
    else:
        y = h - total_h - pad_y

    for line in lines:
        _draw_line(img, draw, line, y, size, stroke, color)
        y += line_h


async def _fetch_emoji(*texts):
    """Download the pictures for the emoji in the captions (cached on disk)."""
    wanted = {val for text in texts for kind, val, _ in textlayout.tokens(text) if kind == 'e'}
    await asyncio.gather(*(asyncio.to_thread(artwork.fetch_emoji, e) for e in wanted))


def make_overlay(width, height, pos, top_text, bottom_text, color='#white'):
    """A transparent RGBA layer carrying the meme text."""
    canvas = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    with fonts.DRAW_LOCK:   # the fallback fonts are shared with quotes and charts
        _draw_captions(canvas, pos, top_text, bottom_text, color)
    return canvas


def _draw_captions(canvas, pos, top_text, bottom_text, color):
    if top_text and bottom_text:
        _draw_caption_block(canvas, top_text, 'h', color)
        _draw_caption_block(canvas, bottom_text, 'l', color)
    elif top_text:
        _draw_caption_block(canvas, top_text, 'm' if pos == 'm' else 'h', color)
    elif bottom_text:
        _draw_caption_block(canvas, bottom_text, 'l', color)


async def mmf_cmd(ev):
    """.mmf [l|m|h] [#colour] <text>: meme-ify the replied media and send it as a sticker."""
    reply = await ev.get_reply_message()
    parsed = parse_args(ui.arg_of(ev))
    if not reply or not reply.media or not parsed:
        return await ui.say(ev, ui.card('Usage', [
            'Reply to a photo, sticker, GIF, video, or video sticker with:',
            '<code>.mmf bottom text</code>  ·  <code>.mmf h top text</code>',
            '<code>.mmf m center text</code>  ·  <code>.mmf top ; bottom</code>',
            '<code>.mmf #black text</code>  ·  #white is the default',
            '<code>.mmf #red text</code>  ·  #yellow #green #blue',
            '#cyan #pink #orange #purple',
        ]), 10)
    if convert.classify(reply) is None:
        return await ui.say(ev, ui.card('Unsupported media', ['Reply to a photo, static sticker, GIF, video, or .webm sticker']), 8)
    emoji = (getattr(reply.file, 'emoji', None) if reply.sticker else None) or '🔥'

    async def work():
        async with state.SLOTS:
            await _fetch_emoji(*parsed[1:3])
            sticker = await convert.from_message(reply, lambda w, h: make_overlay(w, h, *parsed))
        return sticker

    try:
        sticker = await ui.with_progress(ev, 'Making sticker', work())
    except Exception as e:
        log.error('.mmf failed', exc_info=True, extra={'task': '.mmf'})
        return await ui.say(ev, ui.card('Sticker failed', [html.escape(str(e)[:250], False)]), 10)
    try:
        await stickers.send(ev.chat_id, sticker, emoji, reply_to=reply.id)
    except Exception as e:
        log.error('.mmf failed', exc_info=True, extra={'task': '.mmf'})
        return await ui.say(ev, ui.card('Sticker failed', [html.escape(str(e)[:250], False)]), 10)
    stickers.autopack(ev.chat_id, sticker, emoji, 'mmf')


COMMANDS = [
    Command(('mmf',), mmf_cmd, '.mmf [l|m|h] [#colour] text', 'meme text sticker from the replied media', 'Stickers',
            guide='.mmf h TOP ; BOTTOM  ·  .mmf m HELLO  ·  .mmf BOTTOM TEXT  ·  .mmf h #black BLACK TOP  ·  .mmf #yellow HELLO'),
]
