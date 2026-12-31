"""Quote rendering: draws one message as a bubble image, with its avatar, name, reply and media."""
import asyncio
from PIL import Image
from PIL import ImageDraw
from PIL import ImageChops
from telethon import types
from bot.quotes import fonts
from bot.core import settings
from bot.quotes.artwork import CE, fetch_custom, fetch_emoji
from bot.quotes.bubbles import avatar, bubble, color_of, media, media_label, sender_of
from bot.quotes.textlayout import draw_line, line_width, message_tokens, to_runs, tokens, wrap
from bot.quotes.webm import make_webm


THEMES = {
    'dark': ((34, 26, 48),), 'light': ((255, 255, 255),), 'amoled': ((0, 0, 0),),
    'ocean': ((15, 45, 80), (20, 100, 120)), 'sunset': ((90, 30, 80), (170, 70, 50)),
    'forest': ((14, 40, 30), (40, 90, 60)), 'candy': ((255, 214, 232), (214, 228, 255)),
    'royal': ((30, 20, 80), (90, 30, 120)), 'blood': ((35, 5, 10), (110, 15, 30)),
}


async def render(m, o, tmp):
    snd, name = await sender_of(m)
    col = color_of(snd, name)
    name_toks = tokens(name.replace('\n', ' '), base=settings.B)
    status = getattr(getattr(snd, 'emoji_status', None), 'document_id', None)
    still, video = await media(m, tmp)

    reply = None
    if o['reply'] and m.is_reply:
        try:
            r = await m.get_reply_message()
            if r and not r.action:
                rs, rname = await sender_of(r)
                rtext = (r.message or '').split('\n')[0][:200] or media_label(r) or 'Message'
                reply = (tokens(rname, base=settings.B), tokens(rtext), color_of(rs, rname))
        except Exception:
            pass

    ids = [e.document_id for e in (m.entities or []) if isinstance(e, types.MessageEntityCustomEmoji)]
    await fetch_custom(ids + ([status] if status else []))
    if status in CE:
        name_toks += [('t', ' ', 0), ('c', status, 0)]

    body = message_tokens(m, o['style'])
    label = media_label(m)
    if still is None and label:
        body = tokens(label, base=settings.B) + ([('t', '\n', 0)] + body if body else [])
    if not body and still is None:
        body = tokens('Unsupported message')

    previews = []
    wp = getattr(m.media, 'webpage', None) if m.media else None
    if isinstance(wp, types.WebPage):
        for text, st, lines, shade in ((wp.site_name, settings.B, 1, 'accent'), (wp.title, settings.B, 2, 'fg'), (wp.description, 0, 3, 'sub')):
            if text:
                previews.append((tokens(text[:400], base=st), lines, shade))

    every = name_toks + body + (reply[0] + reply[1] if reply else []) + [t for p in previews for t in p[0]]
    wanted = {val for kind, val, _ in every if kind == 'e'}
    await asyncio.gather(*(asyncio.to_thread(fetch_emoji, e) for e in wanted))
    av = await avatar(snd, name, col)
    # Drawing is CPU work: run it in a worker thread so other commands keep answering
    return await asyncio.to_thread(_compose_locked, m, o, name_toks, body, still, video, reply, previews, col, av)


def _compose_locked(*args):
    with fonts.DRAW_LOCK:
        return compose(*args)


def compose(m, o, name_toks, body, still, video, reply, previews, col, av):
    """Draw one message on its own canvas. Pure PIL work, no network: safe to run off the event loop."""
    colors = o['colors']
    lum = sum(.299 * c[0] + .587 * c[1] + .114 * c[2] for c in colors) / len(colors)
    light = lum > 150
    fg = (20, 20, 24) if light else (255, 255, 255)
    sub = (95, 95, 110) if light else (185, 185, 200)
    link = (30, 100, 210) if light else (120, 185, 255)
    accent = tuple(int(c * .65) for c in col) if light else col

    head = wrap(name_toks, limit=1)[0]
    text = wrap(body) if body else []
    quoted = None
    if reply:
        quoted = (wrap(reply[0], settings.MAXW - 8 * settings.S, 1)[0], wrap(reply[1], settings.MAXW - 8 * settings.S, 1)[0], reply[2])
    pv = []
    for toks, limit, shade in previews:
        pv += [(line, {'accent': accent, 'fg': fg, 'sub': sub}[shade]) for line in wrap(toks, settings.MAXW - 8 * settings.S, limit)]

    mw = mh = 0
    if still:
        w, h = still.size
        scale = min(settings.MAXW / w, settings.MH / h)
        mw, mh = max(2, int(w * scale)), max(2, int(h * scale))

    widths = [line_width(head), mw, 60] + [line_width(x) for x in text]
    if quoted:
        widths.append(max(line_width(quoted[0]), line_width(quoted[1])) + 8 * settings.S)
    widths += [line_width(x) + 8 * settings.S for x, _ in pv]
    cw = int(min(max(widths), settings.MAXW + 10 * settings.S))
    bw = cw + 2 * settings.PAD
    bh = settings.PAD + settings.LH + (2 * settings.LH + settings.G if quoted else 0) + len(text) * settings.LH + (settings.G + len(pv) * settings.LH if pv else 0) \
        + (mh + (settings.G if text or pv else 0) if still else 0) + settings.PAD
    ch = max(bh, settings.AV)
    bx = settings.AV + settings.G
    cv = Image.new('RGBA', (bx + bw, ch), (0, 0, 0, 0))
    cv.alpha_composite(bubble((bw, bh), colors), (bx, 0))
    d = ImageDraw.Draw(cv)
    cv.alpha_composite(av, (0, ch - settings.AV))

    x, y = bx + settings.PAD, settings.PAD
    draw_line(cv, d, head, x, y, accent, accent)
    y += settings.LH
    if quoted:
        d.rounded_rectangle((x, y + 4, x + 2 * settings.S, y + 2 * settings.LH - 4), radius=settings.S, fill=quoted[2])
        draw_line(cv, d, quoted[0], x + 8 * settings.S, y, quoted[2], link)
        draw_line(cv, d, quoted[1], x + 8 * settings.S, y + settings.LH, sub, link)
        y += 2 * settings.LH + settings.G

    overlays = []

    def put_media(top):
        im = still.resize((mw, mh), Image.LANCZOS)
        if not m.sticker:
            mask = Image.new('L', (mw, mh), 0)
            ImageDraw.Draw(mask).rounded_rectangle((0, 0, mw - 1, mh - 1), radius=12 * settings.S, fill=255)
            im.putalpha(ImageChops.multiply(im.getchannel('A'), mask))
        cv.alpha_composite(im, (x, top))
        if video:
            overlays.append((x, top, mw, mh, video, bool(m.sticker)))

    if still and not pv:
        put_media(y)
        y += mh + (settings.G if text else 0)
    for line in text:
        draw_line(cv, d, line, x, y, fg, link)
        y += settings.LH
    if pv:
        y += settings.G
        d.rounded_rectangle((x, y + 2, x + 2 * settings.S, y + len(pv) * settings.LH - 2), radius=settings.S, fill=accent)
        for line, shade in pv:
            draw_line(cv, d, line, x + 8 * settings.S, y, shade, link)
            y += settings.LH
        if still:
            put_media(y + settings.G)
    return cv, overlays

__all__ = ["THEMES", "make_webm", "render", "to_runs", "wrap"]
