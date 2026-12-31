"""Text layout for quotes: splitting into runs and lines, wrapping, and drawing text."""
import unicodedata
from telethon import types
from bot.quotes import bidi, fonts
from bot.core import settings
from bot.quotes.artwork import CE, emoji_image


BMP_EMOJI = set('⌚⌛⏩⏪⏫⏬⏰⏳◽◾☔☕♈♉♊♋♌♍♎♏♐♑♒♓♿⚓⚡⚪⚫⚽⚾⛄⛅⛎⛔⛪⛲⛳⛵⛺⛽✅✊✋✨❌❎❓❔❕❗➕➖➗➰➿⬛⬜⭐⭕')


def cluster(s, i):
    c, n = s[i], len(s)
    o = ord(c)
    nxt = s[i + 1] if i + 1 < n else ''
    if c in '#*0123456789':
        j = i + 1 + (nxt == '\ufe0f')
        return j + 1 - i if j < n and s[j] == '\u20e3' else 0
    if 0x1F1E6 <= o <= 0x1F1FF:
        return 2 if nxt and 0x1F1E6 <= ord(nxt) <= 0x1F1FF else 1
    emoji = c in BMP_EMOJI or (0x1F000 <= o <= 0x1FAFF and not 0x1F100 <= o <= 0x1F1E5) or o in (0x1F18E,) or 0x1F191 <= o <= 0x1F19A
    if not emoji and not (nxt == '\ufe0f' and o > 0x2000):
        return 0
    j = i + 1
    while j < n:
        x = ord(s[j])
        if x == 0xFE0F or 0x1F3FB <= x <= 0x1F3FF or 0xE0020 <= x <= 0xE007F:
            j += 1
        elif x == 0x200D and j + 1 < n:
            j += 2
        else:
            break
    return j - i


def tokens(text, styles=None, custom=None, base=0):
    styles, custom = styles or {}, custom or {}
    out, i, off = [], 0, 0
    while i < len(text):
        if off in custom:
            eid, length = custom[off]
            out.append(('c', eid, base))
            end = off + length
            while i < len(text) and off < end:
                off += 2 if ord(text[i]) > 0xFFFF else 1
                i += 1
            continue
        st = styles.get(off, 0) | base
        k = cluster(text, i)
        if k:
            part = text[i:i + k]
            out.append(('e', part, st))
        else:
            k = 1
            part = text[i]
            if part not in '\ufe0f\ufe0e':
                out.append(('t', part, st))
        i += k
        off += sum(2 if ord(x) > 0xFFFF else 1 for x in part)
    return out


def width(run):
    kind, val, st, path = run
    if kind != 't':
        return settings.EW
    return fonts.font(path).getlength(val) + (2 if fonts.fake_bold(st, path) else 0)


def line_width(line):
    return sum(map(width, line))


def _extend(runs, tok):
    """Add one token to a list of runs, exactly as to_runs does. Changes runs in place."""
    kind, val, st = tok
    if kind != 't':
        runs.append([kind, val, st, ''])
        return
    prev = runs[-1] if runs and runs[-1][0] == 't' else None
    joins = unicodedata.category(val).startswith('M') or val in '\u200c\u200d'
    if joins and prev and (val in '\u200c\u200d' or fonts.has(prev[3], val)):
        prev[1] += val
        return
    val, st, path = fonts.pick(val, st)
    if not val:
        return
    if prev and prev[2] == st and prev[3] == path:
        prev[1] += val
    else:
        runs.append(['t', val, st, path])


def to_runs(toks):
    runs = []
    for tok in toks:
        _extend(runs, tok)
    return runs


def wrap(toks, maxw=settings.MAXW, limit=None):
    lines, word, x = [[]], [], 0
    # Text direction of every paragraph, and of every wrapped line
    plain = ''.join(t[1] if t[0] == 't' else ' ' for t in toks)
    bases = [bidi.strong(p) or 'L' for p in plain.split('\n')]
    line_bases, para = [], 0

    def place(part):
        nonlocal x
        w = line_width(part)
        if x + w > maxw and lines[-1]:
            lines.append([])
            x = 0
        lines[-1] += part
        x += w

    def flush():
        if not word:
            return
        runs = to_runs(word)
        if line_width(runs) <= maxw:
            place(runs)
        else:
            # Long word (no spaces, e.g. CJK or a URL): cut it where the next character would pass the width.
            # The runs of the current chunk are kept as the chunk grows, so each character costs the same,
            # instead of re-laying out the whole chunk for every character.
            chunk, chunk_runs = [], []
            for t in word:
                joins = t[0] == 't' and (unicodedata.category(t[1]).startswith('M') or t[1] in '\u200c\u200d')
                if chunk and not joins:
                    trial = [list(r) for r in chunk_runs]
                    _extend(trial, t)
                    if line_width(trial) > maxw:
                        place(chunk_runs)
                        chunk, chunk_runs = [], []
                chunk.append(t)
                _extend(chunk_runs, t)
            place(chunk_runs)
        word.clear()

    for t in toks:
        if t[0] == 't' and t[1] == '\n':
            flush()
            line_bases += [bases[para]] * (len(lines) - len(line_bases))
            para += 1
            lines.append([])
            x = 0
        elif t[0] == 't' and t[1].isspace():
            flush()
            if lines[-1]:
                space = to_runs([('t', ' ', t[2])])
                lines[-1] += space
                x += line_width(space)
        else:
            word.append(t)
    flush()
    line_bases += [bases[para]] * (len(lines) - len(line_bases))
    cut = bool(limit) and len(lines) > limit
    if cut:
        lines = lines[:limit]
    lines = [bidi.visual(line, base) for line, base in zip(lines, line_bases)]
    if cut:
        dots = to_runs([('t', '…', 0)])
        lines[-1] = dots + lines[-1] if line_bases[limit - 1] == 'R' else lines[-1] + dots
    return lines


def draw_line(cv, d, line, x, y, color, accent):
    base = y + settings.FS
    for run in line:
        kind, val, st, path = run
        w = width(run)
        col = accent if st & settings.LINK else color
        if st & settings.SPOIL:
            d.rounded_rectangle((x, y + 6, x + w, y + settings.LH - 6), radius=8, fill=(128, 128, 140, 255))
        elif kind == 't':
            fake = 1 if fonts.fake_bold(st, path) else 0
            d.text((x, base), val, font=fonts.font(path), fill=col, anchor='ls', stroke_width=fake, stroke_fill=col)
        else:
            im = emoji_image(kind, val)
            if im:
                cv.alpha_composite(im, (int(x), int(base - settings.FS * 0.95)))
            elif kind == 'e':
                d.text((x, base), val[0], font=fonts.font(fonts.face(0)), fill=col, anchor='ls')
        if st & (settings.U | settings.LINK):
            d.line((x, base + 6, x + w, base + 6), fill=col, width=settings.S)
        if st & settings.STRIKE:
            d.line((x, base - settings.FS * 0.3, x + w, base - settings.FS * 0.3), fill=col, width=settings.S)
        x += w


ENTITY_STYLE = {
    types.MessageEntityBold: settings.B, types.MessageEntityItalic: settings.I, types.MessageEntityCode: settings.MONO,
    types.MessageEntityPre: settings.MONO, types.MessageEntityUnderline: settings.U, types.MessageEntityStrike: settings.STRIKE,
    types.MessageEntityUrl: settings.LINK, types.MessageEntityTextUrl: settings.LINK,
    types.MessageEntityMention: settings.LINK, types.MessageEntityMentionName: settings.LINK, types.MessageEntityHashtag: settings.LINK,
    types.MessageEntityBotCommand: settings.LINK, types.MessageEntityEmail: settings.LINK, types.MessageEntityPhone: settings.LINK,
}


def message_tokens(m, base):
    styles, custom = {}, {}
    for e in (m.entities or []):
        if isinstance(e, types.MessageEntityCustomEmoji):
            if e.document_id in CE:
                custom[e.offset] = (e.document_id, e.length)
            continue
        flag = ENTITY_STYLE.get(type(e), 0)   # spoilers have no style: the quote shows their words
        for i in range(e.offset, e.offset + e.length):
            styles[i] = styles.get(i, 0) | flag
    return tokens(m.message or '', styles, custom, base)
