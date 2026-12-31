"""Profile card: .c details [50-10k], a cyber-style card for the person you reply to in a group.

Built only from the messages already in the chat and the user's Telegram profile. No AI is used, so it costs no
tokens and no AI quota. Every number on the card is a rule applied to the same messages, so the same messages
always give the same card.
"""
import math
import re
from collections import Counter
from datetime import timedelta
from statistics import mean

from PIL import Image, ImageDraw, ImageFilter
from telethon.tl.functions.users import GetFullUserRequest

from bot.core import pacing
from bot.charts import activity, draw
from bot.core import settings, state, ui
from bot.quotes import fonts
from bot.commands.registry import Command

MIN_SCAN, MAX_SCAN, DEFAULT_SCAN = 50, 10000, 500

URL = re.compile(r'https?://|t\.me/|www\.', re.I)
EMOJI = re.compile('[\U0001F300-\U0001FAFF\u2600-\u27BF]')

W, H = 1080, 1040
CYAN, MAGENTA, GOLD = (0, 240, 255), (255, 46, 156), (255, 200, 80)
TEXT, MUTED, DARK = (232, 238, 255), (140, 150, 190), (10, 12, 28)

# Weights of the report card parts (they add up to 1) and the sample size that pulls small samples toward neutral
WEIGHTS = {'activity': 0.30, 'conversation': 0.25, 'expression': 0.25, 'variety': 0.20}
PRIOR_WEIGHT = 40   # messages' worth of "unknown": with 40 messages, the score is half the data and half neutral


# ================= analysis (pure, no network) =================

def parse_size(arg):
    """'500' -> 500, '10k' -> 10000, '1.5k' -> 1500. None when it is not a number from 50 to 10k."""
    found = re.fullmatch(r'(\d+(?:\.\d+)?)\s*([kK]?)', arg.strip())
    if not found:
        return None
    n = int(float(found[1]) * (1000 if found[2] else 1))
    return n if MIN_SCAN <= n <= MAX_SCAN else None


def to_record(m):
    """The parts of a Telethon message the analysis uses. Kept small so tests can build records directly."""
    sticker = m.sticker
    return {'text': m.raw_text or '', 'date': m.date, 'reply': m.reply_to_msg_id is not None,
            'sticker': sticker.id if sticker else None,
            'sticker_emoji': (getattr(m.file, 'emoji', None) or '🙂') if sticker else None,
            'sticker_msg': m if sticker else None,
            'media': bool(m.media) and not sticker}


def _ratio(part, whole):
    return part / whole if whole else 0.0


def _shouty(text):
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 8 and sum(c.isupper() for c in letters) / len(letters) >= 0.7


def _week_start(d, zone):
    local = d.astimezone(zone).date()
    return local - timedelta(days=local.weekday())


# (name shown on the card, how strong the trait is, the strength where it counts as the trait)
def _traits(s):
    return [
        ('Night owl', s['late_share'], 0.25),
        ('Sticker fiend', s['sticker_share'], 0.2),
        ('Curious mind', _ratio(s['questions'], s['texts']), 0.2),
        ('Hype beast', _ratio(s['exclaims'] + s['shouty'], s['total']), 0.2),
        ('Link dropper', _ratio(s['links'], s['total']), 0.1),
        ('Playful soul', _ratio(s['emoji_msgs'], s['total']), 0.3),
        ('Storyteller', _ratio(s['long_texts'], s['texts']), 0.2),
        ('Blunt talker', _ratio(s['short_texts'], s['texts']), 0.6),
        ('Conversationalist', _ratio(s['replies'], s['total']), 0.35),
    ]


def personality(s):
    """One or two words: the trait that stands out most. 'Steady chatter' when none stands out."""
    best = max(_traits(s), key=lambda t: t[1] / t[2])
    return best[0] if best[1] / best[2] >= 1 else 'Steady chatter'


def report_card(records, zone):
    """The four parts of the report card, each 0 to 1, and the weighted score with a small-sample pull.

    activity: weeks with at least one message, out of the weeks between their first and last message.
    conversation: how often they reply. Replying to half of their messages counts as full marks.
    expression: words per text message (8 words is full marks); stickers and media count half.
    variety: unique texts out of all texts, so copy-pasted spam scores low. No text at all counts as neutral.
    A sample under about 40 messages is pulled toward neutral 0.5, because a short history says little."""
    total = len(records)
    dates = [r['date'] for r in records if r['date']]
    weeks = {_week_start(d, zone) for d in dates}
    if dates:
        first, last = min(weeks), max(weeks)
        span_weeks = (last - first).days // 7 + 1
        activity_part = min(1.0, len(weeks) / span_weeks)
    else:
        activity_part = 0.0
    replies = sum(r['reply'] for r in records)
    conversation = min(1.0, _ratio(replies, total) * 2)
    expression = mean(
        min(1.0, len(r['text'].split()) / 8) if r['text'] else (0.5 if (r['sticker'] or r['media']) else 0.0)
        for r in records) if total else 0.0
    texts = [r['text'].strip().lower() for r in records if r['text']]
    variety = _ratio(len(set(texts)), len(texts)) if texts else 0.5
    parts = {'activity': activity_part, 'conversation': conversation, 'expression': expression, 'variety': variety}
    raw = sum(WEIGHTS[k] * v for k, v in parts.items())
    pulled = (raw * total + 0.5 * PRIOR_WEIGHT) / (total + PRIOR_WEIGHT) if total else 0.5
    return parts, pulled


def _grade(percent):
    if percent >= 90:
        return 'S+'
    if percent >= 80:
        return 'S'
    if percent >= 68:
        return 'A'
    if percent >= 52:
        return 'B'
    return 'C'


def analyse(records, zone):
    """Statistics, personality, 24h rhythm, grade, report card (0–100 + 4 parts), and stars (1–5)."""
    total = len(records)
    texts = [r for r in records if r['text']]
    word_counts = [len(r['text'].split()) for r in texts]
    stickers, first = Counter(), {}
    for r in records:
        if r['sticker']:
            stickers[r['sticker']] += 1
            first.setdefault(r['sticker'], r)
    dates = [r['date'] for r in records if r['date']]
    hours = [0] * 24
    for d in dates:
        hours[d.astimezone(zone).hour] += 1
    days = {d.astimezone(zone).date() for d in dates}
    span_days = max(1, (max(days) - min(days)).days + 1) if days else 1
    peak_hour = max(range(24), key=lambda h: hours[h]) if dates else 0
    replies = sum(r['reply'] for r in records)
    parts, pulled = report_card(records, zone)
    percent = max(0, min(100, round(100 * pulled)))
    stats = {
        'total': total,
        'active_days': len(days),
        'span_days': span_days,
        'msgs_per_day': round(total / max(1, len(days)), 1),
        'avg_words': round(mean(word_counts), 1) if word_counts else 0.0,
        'hours': hours,
        'peak_hour': peak_hour,
        'replies': replies,
        'reply_rate': round(100 * _ratio(replies, total)),
        'texts': len(texts),
        'questions': sum('?' in r['text'] for r in texts),
        'exclaims': sum('!' in r['text'] for r in texts),
        'shouty': sum(_shouty(r['text']) for r in texts),
        'links': sum(bool(URL.search(r['text'])) for r in texts),
        'emoji_msgs': sum(bool(EMOJI.search(r['text'])) for r in texts),
        'short_texts': sum(w <= 3 for w in word_counts),
        'long_texts': sum(w >= 20 for w in word_counts),
        'sticker_total': sum(stickers.values()),
        'late_share': _ratio(sum(1 for d in dates if 0 <= d.astimezone(zone).hour < 5), len(dates)),
        'top_sticker': None,
        'percent': percent,
        'grade': _grade(percent),
        'parts': {k: round(100 * v) for k, v in parts.items()},
        'stars': max(1, min(5, round(percent / 20))),
    }
    stats['sticker_share'] = _ratio(stats['sticker_total'], total)
    if stickers:
        key, count = stickers.most_common(1)[0]
        stats['top_sticker'] = {'emoji': first[key]['sticker_emoji'], 'count': count, 'msg': first[key]['sticker_msg']}
    stats['personality'] = personality(stats)
    return stats


# ================= drawing =================

def _glow_outline(img, box, colour, radius, width=3):
    """A rounded outline with a soft halo around it."""
    halo = Image.new('RGBA', img.size, (0, 0, 0, 0))
    ImageDraw.Draw(halo).rounded_rectangle(box, radius, outline=colour + (255,), width=width * 4)
    img.alpha_composite(halo.filter(ImageFilter.GaussianBlur(10)))
    ImageDraw.Draw(img).rounded_rectangle(box, radius, outline=colour + (255,), width=width)


def _star(d, cx, cy, radius, filled, fill_color=GOLD, muted_color=MUTED):
    """A five-point star drawn as vector geometry."""
    points = []
    for i in range(10):
        angle = -math.pi / 2 + i * math.pi / 5
        r = radius if i % 2 == 0 else radius * 0.45
        points.append((cx + r * math.cos(angle), cy + r * math.sin(angle)))
    if filled:
        d.polygon(points, fill=fill_color + (255,))
    else:
        d.line(points + [points[0]], fill=muted_color + (160,), width=3)


def _wrap(text, font, width, max_lines):
    lines, line = [], ''
    for word in text.split():
        trial = (line + ' ' + word).strip()
        if font.getlength(trial) <= width:
            line = trial
        else:
            if line:
                lines.append(line)
            line = word
    if line:
        lines.append(line)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = draw._fit(lines[-1] + '…', font, width)
    return lines


def _resolve_palette(template, avatar_raw, personality_name):
    from bot.charts import cyber
    key = (template or 'aura').strip().lower()
    if key in cyber.PROFILE_TEMPLATES:
        return dict(cyber.PROFILE_TEMPLATES[key])
    return cyber.palette_from_image(avatar_raw, personality_name)


def _parse_details_args(arg):
    """Accept `.c details [template] [50-10k]` or `.c details [50-10k] [template]`."""
    from bot.charts import cyber
    tokens = (arg or '').split()
    template, size = 'aura', DEFAULT_SCAN
    valid_templates = set(cyber.PROFILE_TEMPLATES) | {'aura', 'auto'}
    for tok in tokens:
        low = tok.lower()
        if low in valid_templates:
            template = 'aura' if low == 'auto' else low
            continue
        parsed = parse_size(tok)
        if parsed is None:
            return None, None
        size = parsed
    return template, size


def draw_card(profile, stats, avatar_raw, sticker_raw, path, template='aura'):
    """Draw a square-proportioned (1080x1040) glassmorphic Member Profile dashboard:
    blurred avatar header aura, radial score ring, 4 KPI tiles, smooth 24H spline area curve,
    top sticker showcase, 5-axis Style Radar, and 3D score breakdown + mini signal pills."""
    from bot.charts import cyber

    pal = _resolve_palette(template, avatar_raw, stats.get('personality', ''))
    p, s, a = pal['primary'], pal['secondary'], pal['accent']
    txt, muted, dark = pal['text'], pal['muted'], pal['dark']
    panel_fill = (pal['panel'][0], pal['panel'][1], pal['panel'][2], 218)

    with fonts.DRAW_LOCK:
        W_C, H_C = 1080, 1040
        M, G = 42, 18
        IW = W_C - 2 * M
        img = cyber.tinted_backdrop(W_C, H_C, avatar_raw, pal)
        d = ImageDraw.Draw(img)

        # Top micro-bar: dot + label left, sample badge right
        d.ellipse((M + 6, 46, M + 18, 58), fill=p + (255,))
        draw.draw_text(img, (M + 26, 42), pal['name'], 17, txt, style=settings.B)
        badge_txt = f'{stats["total"]:,} MSGS · {stats.get("span_days", 1)}D'
        bw = int(draw._font(15).getlength(badge_txt)) + 30
        d.rounded_rectangle((W_C - M - bw, 38, W_C - M, 68), radius=15,
                            fill=(12, 16, 28, 210), outline=p + (110,), width=1)
        draw.draw_text(img, (W_C - M - bw / 2, 53), badge_txt, 14, txt, anchor='mm', style=settings.B)

        # Header left: Avatar + floating grade chip + name + personality pill + subtitle
        ax, ay, ar = M + 84, 162, 74
        _glow_outline(img, (ax - ar - 5, ay - ar - 5, ax + ar + 5, ay + ar + 5), p, ar + 5, width=4)
        avatar = None
        if avatar_raw:
            try:
                avatar = draw.avatar_image(avatar_raw, ar * 2, round_=True)
            except Exception:
                avatar = None
        if avatar is not None:
            img.paste(avatar, (ax - ar, ay - ar), avatar)
        else:
            d = ImageDraw.Draw(img)
            d.ellipse((ax - ar, ay - ar, ax + ar, ay + ar), fill=pal['panel_alt'])
            draw.draw_text(img, (ax, ay), (profile['name'][:1] or '?').upper(), 62, txt, anchor='mm', style=settings.B)

        # Floating grade chip
        grade = stats.get('grade', _grade(stats['percent']))
        gx, gy = ax + ar - 12, ay + ar - 12
        d = ImageDraw.Draw(img)
        d.ellipse((gx - 22, gy - 22, gx + 22, gy + 22), fill=a + (255,), outline=dark + (255,), width=4)
        draw.draw_text(img, (gx, gy), grade, 20, dark, anchor='mm', style=settings.B)

        tx = ax + ar + 28
        draw.draw_text(img, (tx, 96), draw._fit(profile['name'], draw._font(42), W_C - tx - 240),
                       42, txt, style=settings.B)
        # Personality pill
        pers_lbl = f'✦ {stats["personality"].upper()}'
        pw_p = int(draw._font(15).getlength(pers_lbl)) + 34
        d = ImageDraw.Draw(img)
        d.rounded_rectangle((tx, 152, tx + pw_p, 184), radius=16,
                            fill=p + (36,), outline=p + (210,), width=2)
        draw.draw_text(img, (tx + pw_p / 2, 168), pers_lbl, 14, txt, anchor='mm', style=settings.B)
        handle = f'@{profile["username"]}' if profile.get('username') else 'Member dossier'
        peak_h = stats.get('peak_hour', 0)
        bio_hint = f'{handle}  ·  Peak {peak_h:02d}:00'
        draw.draw_text(img, (tx, 198), draw._fit(bio_hint, draw._font(17), W_C - tx - 240), 17, muted)

        # Header right: Glowing radial Score Ring gauge + 5 crisp stars
        rx_c, ry_c = W_C - M - 94, 148
        cyber.score_ring(img, (rx_c, ry_c), 58, stats['percent'], p, s,
                         text_color=txt, muted_color=muted, draw_text_fn=draw.draw_text, label='SCORE')
        d = ImageDraw.Draw(img)
        for i in range(5):
            _star(d, rx_c - 48 + i * 24, 226, 9, i < stats['stars'], fill_color=(255, 206, 68), muted_color=muted)

        # Row 1: Unified 4-KPI glass bar
        ky, kh = 266, 108
        cyber.glass_panel(img, (M, ky, W_C - M, ky + kh), p, radius=22, fill=panel_fill, border_alpha=105, width=2)
        kpis = [
            ('MESSAGES', f'{stats["total"]:,}', f'~{stats.get("msgs_per_day", 0)} / day', p),
            ('ACTIVE DAYS', str(stats['active_days']), f'{stats.get("span_days", 1)}d window', s),
            ('REPLY RATE', f'{stats["reply_rate"]}%', f'{stats["replies"]} replies', a),
            ('AVG WORDS', f'{stats.get("avg_words", 0)}', f'{stats["texts"]} text msgs', (255, 196, 72)),
        ]
        kw = IW / 4
        d = ImageDraw.Draw(img)
        for i, (kl, kv, sub, col) in enumerate(kpis):
            kx = M + int(i * kw) + 28
            if i:
                d.line([(M + int(i * kw), ky + 24), (M + int(i * kw), ky + kh - 24)], fill=(255, 255, 255, 28), width=1)
            d.ellipse((kx, ky + 22, kx + 9, ky + 31), fill=col + (255,))
            draw.draw_text(img, (kx + 16, ky + 17), kl, 13, muted, style=settings.B)
            draw.draw_text(img, (kx, ky + 42), kv, 30, txt, style=settings.B)
            draw.draw_text(img, (kx, ky + 79), sub, 13, muted)

        # Row 2: 24H Spline Activity Curve (left 62%) + Top Sticker Showcase (right 38%)
        my, mh = ky + kh + G, 268
        lw = int(IW * 0.62) - G // 2
        rw = IW - lw - G
        cyber.glass_panel(img, (M, my, M + lw, my + mh), p, radius=22, fill=panel_fill, border_alpha=105, top_glow=True)
        draw.draw_text(img, (M + 26, my + 22), '24H ACTIVITY', 15, muted, style=settings.B)
        draw.draw_text(img, (M + lw - 26, my + 22), f'Peak {peak_h:02d}:00', 15, p, anchor='ra', style=settings.B)
        hours = stats.get('hours') or [0] * 24
        cyber.spline_area(img, (M + 48, my + 68, M + lw - 24, my + mh - 42), hours, p, (255, 208, 72),
                          text_color=txt, muted_color=muted, draw_text_fn=draw.draw_text)
        for mark_h in (0, 6, 12, 18, 23):
            mx = M + 48 + (lw - 72) * mark_h / 23
            draw.draw_text(img, (mx, my + mh - 28), f'{mark_h:02d}', 13, muted, anchor='ma')

        # Right card: Top Sticker showcase
        sx = M + lw + G
        cyber.glass_panel(img, (sx, my, sx + rw, my + mh), s, radius=22, fill=panel_fill, border_alpha=105, top_glow=True)
        draw.draw_text(img, (sx + 26, my + 22), 'TOP STICKER', 15, muted, style=settings.B)
        top = stats['top_sticker']
        if top:
            thumb = None
            if sticker_raw:
                try:
                    thumb = draw.avatar_image(sticker_raw, 136, round_=False)
                except Exception:
                    thumb = None
            frame = (sx + 26, my + 68, sx + 168, my + 210)
            d = ImageDraw.Draw(img)
            d.rounded_rectangle(frame, radius=22, fill=(28, 32, 54, 235), outline=s + (175,), width=2)
            if thumb is not None:
                # Rounded sticker clip
                sm = Image.new('L', thumb.size, 0)
                ImageDraw.Draw(sm).rounded_rectangle((0, 0, thumb.width - 1, thumb.height - 1), radius=18, fill=255)
                img.paste(thumb, (frame[0] + 3, frame[1] + 3), sm)
            else:
                draw.draw_text(img, ((frame[0] + frame[2]) / 2, (frame[1] + frame[3]) / 2), top['emoji'], 64, txt, anchor='mm')
            info_x = sx + 190
            draw.draw_text(img, (info_x, my + 78), f'{top["count"]}×', 42, txt, style=settings.B)
            draw.draw_text(img, (info_x, my + 128), 'times sent', 16, muted)
            share_s = round(100 * top['count'] / max(1, stats['total']))
            pill_s = f'{share_s}% of msgs'
            psw = int(draw._font(14).getlength(pill_s)) + 26
            d = ImageDraw.Draw(img)
            d.rounded_rectangle((info_x, my + 164, info_x + psw, my + 194), radius=15,
                                fill=s + (42,), outline=s + (180,), width=1)
            draw.draw_text(img, (info_x + psw / 2, my + 179), pill_s, 14, txt, anchor='mm', style=settings.B)
        else:
            draw.draw_text(img, (sx + rw / 2, my + mh / 2 + 6), 'No stickers yet', 20, muted, anchor='mm')

        # Row 3: 5-Axis Style Radar (left 39%) + Score Breakdown & 4 signal pills (right 61%)
        by, bh = my + mh + G, H_C - (my + mh + G) - 38
        rlw = int(IW * 0.39) - G // 2
        rrw = IW - rlw - G
        cyber.glass_panel(img, (M, by, M + rlw, by + bh), p, radius=22, fill=panel_fill, border_alpha=105)
        draw.draw_text(img, (M + 26, by + 22), 'STYLE RADAR', 15, muted, style=settings.B)
        tot = max(1, stats['total'])
        visuals_score = min(100, round(100 * (stats['sticker_total'] + stats['emoji_msgs']) / tot * 1.4))
        depth_score = min(100, round(stats.get('avg_words', 0) / 14 * 100))
        radar_vals = [
            stats['parts']['activity'],
            stats['parts']['conversation'],
            depth_score,
            stats['parts']['variety'],
            visuals_score,
        ]
        cyber.radar_poly(
            img,
            (M + rlw // 2, by + bh // 2 + 16),
            84,
            ['ACT', 'REP', 'DEP', 'VAR', 'VIS'],
            radar_vals,
            p, s, text_color=txt, muted_color=muted, draw_text_fn=draw.draw_text,
        )

        # Right card: Score Breakdown 3D bars + 4 mini stat pills
        bx = M + rlw + G
        cyber.glass_panel(img, (bx, by, bx + rrw, by + bh), a, radius=22, fill=panel_fill, border_alpha=105)
        draw.draw_text(img, (bx + 26, by + 22), 'SCORE BREAKDOWN', 15, muted, style=settings.B)
        part_items = [
            ('Activity', stats['parts']['activity'], p, s),
            ('Conversation', stats['parts']['conversation'], a, p),
            ('Expression', stats['parts']['expression'], (196, 108, 255), s),
            ('Variety', stats['parts']['variety'], (46, 255, 174), a),
        ]
        for idx, (label, val, c0, c1) in enumerate(part_items):
            py = by + 64 + idx * 42
            draw.draw_text(img, (bx + 26, py), label, 18, txt)
            bar0, bar1 = bx + 172, bx + rrw - 86
            ImageDraw.Draw(img).rounded_rectangle((bar0, py + 4, bar1, py + 20), radius=8, fill=(28, 34, 56, 240))
            fw = max(10, int((bar1 - bar0) * max(0, min(100, val)) / 100)) if val else 0
            if fw:
                cyber.extruded_bar_3d(img, (bar0, py + 4, bar0 + fw, py + 20), c0, c1, depth=5, radius=8)
            draw.draw_text(img, (bx + rrw - 26, py + 1), f'{val}%', 18, c0, anchor='ra', style=settings.B)

        # 4 bottom mini pills
        night_pct = round(100 * stats.get('late_share', 0))
        pills = [
            (f'{stats["questions"]} questions', p),
            (f'{stats["sticker_total"]} stickers', (196, 108, 255)),
            (f'{stats["links"]} links', a),
            (f'{night_pct}% night', (255, 196, 72)),
        ]
        pill_gap = 12
        pw_each = (rrw - 52 - 3 * pill_gap) // 4
        py_pill = by + bh - 56
        d = ImageDraw.Draw(img)
        for idx, (ptxt, pcol) in enumerate(pills):
            px0 = bx + 26 + idx * (pw_each + pill_gap)
            d.rounded_rectangle((px0, py_pill, px0 + pw_each, py_pill + 36), radius=14,
                                fill=pcol + (22,), outline=pcol + (120,), width=1)
            draw.draw_text(img, (px0 + pw_each / 2, py_pill + 18), ptxt, 14, txt, anchor='mm', style=settings.B)

        cyber.save_photo(img, path, quality=92)
    return path


# ================= the command =================

async def bio_of(user):
    try:
        full = await state.client(GetFullUserRequest(user))
        return (full.full_user.about or '').strip()
    except Exception:
        return ''


async def cdetails_cmd(ev):
    """.c details [aura|obsidian|aurora|crimson|neon|arctic|ember] [50-10k]: reply to a person in a group."""
    if not await ui.group_only(ev):
        return
    template, n = _parse_details_args(ui.arg_of(ev))
    if n is None:
        return await ui.say(ev, ui.card('Usage', [
            '<code>.c details 500</code> · auto profile-inspired palette',
            'Templates: <code>aura</code> · <code>obsidian</code> · <code>aurora</code> · <code>crimson</code> · <code>neon</code> · <code>arctic</code> · <code>ember</code>',
            'Example: <code>.c details arctic 1k</code>',
        ]), 10)
    reply = await ev.get_reply_message()
    if reply is None or not reply.sender_id:
        return await ui.say(ev, ui.card('Usage', ['Reply to a message from the person, then send <code>.c details 500</code>']), 8)
    user = await reply.get_sender()
    if user is None or getattr(user, 'bot', False) or getattr(user, 'deleted', False):
        return await ui.say(ev, ui.card('Not a person', ['Bots and deleted accounts have no profile card']), 8)

    async def job():
        records = [to_record(m) async for m in state.client.iter_messages(ev.chat_id, from_user=user, limit=n, wait_time=pacing.scan_wait())]
        if not records:
            return await ui.say(ev, ui.card('No messages', [f'No messages from them in the last {n}']), 8)
        stats = analyse(records, activity.local_zone())
        name = ui.display_name(user)
        profile = {'name': name, 'username': getattr(user, 'username', None), 'bio': await bio_of(user)}
        avatar_raw = await activity.avatar_bytes(user)
        sticker_raw = None
        if stats['top_sticker'] and stats['top_sticker']['msg'] is not None:
            sticker_raw = await activity.media_thumb(stats['top_sticker']['msg'])
        await activity.send_chart(
            ev, lambda path: draw_card(profile, stats, avatar_raw, sticker_raw, path, template=template),
            f'Profile dossier · {name} · Grade {stats["grade"]} ({stats["percent"]}%)')
    await ui.with_progress(ev, 'Scanning profile', job())


COMMANDS = [
    Command(('c details',), cdetails_cmd, '.c details [theme] [50-10k]', 'profile-inspired dossier card',
            'Activity and charts', guide='.c details obsidian 500 (reply to a person)'),
]
