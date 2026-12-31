"""`.c sum`: Premium AI chat recap infographic card + structured Telegram caption.

Syntax:
- `.c sum`                       — recap last 150 messages with auto neon theme
- `.c sum [count]`               — recap last N messages (10–1000)
- `.c sum [theme] [count]`       — pick a premium template: neon, obsidian, aurora, crimson, arctic, ember
- Reply to any message with `.c sum` to recap from that message onward.

Delivers:
1. A high-resolution 1080px infographic card featuring:
   - 4-card KPI telemetry strip (Messages, Participants, Peak Hour, Pace msg/hr)
   - 3D extruded Top Contributors horizontal bar chart with circular avatars
   - Tilted 3D Content Mix Donut (Text / Replies / Media / Stickers / Links)
   - 24-hour Activity Pulse Sparkline
   - Trending Topics pill deck
   - Structured AI Summary panel (Mood TL;DR + crisp key takeaway bullets)
2. A clean, Telegram-friendly caption (<pre> mood + <blockquote expandable> recap).
"""
import asyncio
import html
import logging
import re
import shutil
import tempfile
from collections import Counter

from PIL import ImageDraw

from bot.ai import assistant, providers
from bot.charts import activity, cyber, draw
from bot.commands.registry import Command
from bot.core import links, markup, pacing, settings, state, ui
from bot.quotes import fonts

log = logging.getLogger(__name__)

W = 1080
MARGIN, PAD, GAP = 46, 26, 20
DEFAULT_COUNT, MIN_COUNT, MAX_COUNT = 150, 10, 1000
VALID_TEMPLATES = tuple(cyber.PROFILE_TEMPLATES.keys())

URL_RE = re.compile(r'https?://|t\.me/|www\.', re.I)


def _parse_args(raw):
    """Parse `.c sum [theme] [count]` in any order."""
    theme, count = 'neon', DEFAULT_COUNT
    for tok in (raw or '').split():
        low = tok.lower()
        if low in VALID_TEMPLATES:
            theme = low
        elif tok.isdecimal():
            count = max(MIN_COUNT, min(int(tok), MAX_COUNT))
    return theme, count


def _palette(theme_name):
    return dict(cyber.PROFILE_TEMPLATES.get(theme_name, cyber.PROFILE_TEMPLATES['neon']))


def _extract_stats(msgs, zone):
    """Compute real chat analytics from Telethon messages."""
    people = Counter()
    sender_obj = {}
    hours = [0] * 24
    freq = Counter()
    mix = Counter()
    for m in msgs:
        name = ui.display_name(m.sender) if m.sender else (m.post_author or 'Anonymous')
        people[name] += 1
        if m.sender and name not in sender_obj:
            sender_obj[name] = m.sender
        if m.date:
            hours[m.date.astimezone(zone).hour] += 1
        text = m.raw_text or ''
        if m.sticker or getattr(m, 'gif', None):
            mix['Stickers'] += 1
        elif m.photo or m.video or m.voice or m.document:
            mix['Media'] += 1
        elif URL_RE.search(text):
            mix['Links'] += 1
        elif m.reply_to_msg_id:
            mix['Replies'] += 1
        else:
            mix['Text'] += 1
        for w in set(assistant.words_of(text)):
            freq[w] += 1

    span_mins = 1
    if len(msgs) >= 2 and msgs[0].date and msgs[-1].date:
        span_mins = max(1, int((msgs[-1].date - msgs[0].date).total_seconds()) // 60)
    span_lbl = f'{span_mins // 60}h {span_mins % 60}m' if span_mins >= 60 else f'{span_mins}m'
    pace = round(len(msgs) * 60 / span_mins) if span_mins >= 1 else len(msgs)
    peak_h = max(range(24), key=lambda h: hours[h]) if any(hours) else 0
    topics = [w for w, c in freq.most_common(12) if c > 1][:6] or [w for w, _ in freq.most_common(6)]
    top_people = people.most_common(5)
    first_t = msgs[0].date.astimezone(zone).strftime('%H:%M') if msgs[0].date else '00:00'
    last_t = msgs[-1].date.astimezone(zone).strftime('%H:%M') if msgs[-1].date else '00:00'

    return {
        'total': len(msgs),
        'people_count': len(people),
        'span': span_lbl,
        'window': f'{first_t}–{last_t}',
        'pace': pace,
        'hours': hours,
        'peak_h': peak_h,
        'topics': topics,
        'top_people': top_people,
        'sender_obj': sender_obj,
        'mix': [(k, v) for k, v in mix.most_common(5) if v > 0],
    }


def _extractive_fallback(msgs, stats):
    """Smart non-AI fallback recap when no AI key is set or quota is exhausted."""
    top_name = stats['top_people'][0][0] if stats['top_people'] else 'Members'
    top_n = stats['top_people'][0][1] if stats['top_people'] else 0
    topics_str = ', '.join(stats['topics'][:4]) or 'general chat'
    mood = f'Active chat covering {topics_str} ({stats["total"]} messages in {stats["span"]}).'
    bullets = [
        f'{top_name} led the conversation with {top_n} messages.',
        f'Peak activity hit around {stats["peak_h"]:02d}:00 at ~{stats["pace"]} msgs/hour.',
    ]
    if stats['topics']:
        bullets.append('Hot topics: ' + ', '.join(stats['topics'][:5]))
    # Pick 1–2 longest substantive lines as context highlights
    substantive = [m for m in msgs if m.raw_text and len(m.raw_text.split()) >= 6]
    if substantive:
        sample = max(substantive, key=lambda m: len(m.raw_text))
        who = ui.display_name(sample.sender) if sample.sender else 'Someone'
        bullets.append(f'{who[:18]}: "{ " ".join(sample.raw_text.split())[:88] }"')
    return mood, bullets[:4], ''


def _ai_recap(msgs, stats):
    """Return (mood_line, bullets_list, moment_line) using AI when available, else extractive fallback."""
    if not providers.ai_ready():
        return _extractive_fallback(msgs, stats)
    names = {m.id: (ui.display_name(m.sender) if m.sender else (m.post_author or 'Anonymous')) for m in msgs}
    lines = []
    for m in msgs[-180:]:
        to = f' (to {names[m.reply_to_msg_id]})' if m.reply_to_msg_id in names else ''
        lines.append(f'{names[m.id]}{to}: {assistant.label(m)[:220]}')
    system = (
        'You summarize Telegram group chats for a sleek visual infographic card. '
        'Output EXACTLY this structure with no markdown bold, no headings, no URLs:\n'
        'MOOD: <one punchy sentence capturing the overall vibe and main topic>\n'
        '- <concise takeaway 1, max 110 chars, keep real names>\n'
        '- <concise takeaway 2, max 110 chars>\n'
        '- <concise takeaway 3, max 110 chars>\n'
        '- <concise takeaway 4, max 110 chars>\n'
        'MOMENT: <one funny or standout highlight line, max 110 chars>'
    )
    try:
        raw = providers.ai_text(
            system,
            '\n'.join(lines)[:9000],
            providers.all_keys(),
            settings.MODELS[::-1],
            480,
            True,
        )
        mood, bullets, moment = '', [], ''
        for ln in (raw or '').splitlines():
            s = re.sub(r'\*\*|__|`|#+', '', ln).strip()
            if not s:
                continue
            if re.match(r'^MOOD\s*:', s, re.I):
                mood = re.sub(r'^MOOD\s*:\s*', '', s, flags=re.I).strip()
            elif re.match(r'^MOMENT\s*:', s, re.I):
                moment = re.sub(r'^MOMENT\s*:\s*', '', s, flags=re.I).strip()
            elif re.match(r'^[-*•✦]\s+', s):
                bullets.append(re.sub(r'^[-*•✦]\s+', '', s).strip()[:130])
            elif not mood:
                mood = s[:140]
        if mood and bullets:
            return mood[:150], bullets[:5], moment[:140]
    except Exception:
        log.warning('.c sum AI recap failed; using extractive summary', exc_info=True)
    return _extractive_fallback(msgs, stats)


def _measure(text, size, style=0):
    total = 0.0
    for piece, path in draw.text_runs(text, style):
        if path == draw.EMOJI:
            total += size * 1.2 + 3
        else:
            total += fonts.font(path, size).getlength(piece)
    return total


def _wrap(text, size, max_w, max_lines=3, style=0):
    out, line = [], ''
    for word in (text or '').split():
        trial = f'{line} {word}'.strip()
        if _measure(trial, size, style) <= max_w:
            line = trial
        else:
            if line:
                out.append(line)
            line = word
    if line:
        out.append(line)
    if len(out) > max_lines:
        out = out[:max_lines]
        while out[-1] and _measure(out[-1] + '…', size, style) > max_w:
            out[-1] = out[-1][:-1]
        out[-1] = out[-1].rstrip() + '…'
    return out


def render_card(chat_title, stats, avatars, mood, bullets, moment, theme_name, path):
    """Render a polished, balanced 1080x1060 SQUARE glassmorphic `.c sum` editorial infographic."""
    pal = _palette(theme_name)
    p, s, a = pal['primary'], pal['secondary'], pal['accent']
    txt, muted = pal['text'], pal['muted']
    panel_fill = (pal['panel'][0], pal['panel'][1], pal['panel'][2], 222)

    W_S, H_S = 1080, 1060
    M, G = 42, 18
    IW = W_S - 2 * M
    accent_seq = (p, s, a, (182, 112, 255), (255, 208, 72))

    # Pick top contributor avatar to softly tint the top header glow
    top_av = avatars.get(stats['top_people'][0][0]) if stats['top_people'] else None

    with fonts.DRAW_LOCK:
        img = cyber.tinted_backdrop(W_S, H_S, top_av, pal)
        d = ImageDraw.Draw(img)

        # Header row
        d.ellipse((M + 6, 48, M + 18, 60), fill=p + (255,))
        draw.draw_text(img, (M + 26, 44), f'{pal["name"]} · EXECUTIVE RECAP', 16, p, style=settings.B)
        head_title = draw._fit((chat_title or 'Group Chat').upper(), draw._font(36), IW - 220)
        draw.draw_text(img, (M + 6, 70), head_title, 36, txt, style=settings.B)

        # Right badge: window + total
        w_txt = f'{stats["window"]}  ·  {stats["span"]}'
        bw = max(176, int(draw._font(14).getlength(w_txt)) + 34)
        d.rounded_rectangle((W_S - M - bw, 46, W_S - M, 98), radius=16,
                            fill=(12, 16, 28, 215), outline=s + (140,), width=2)
        draw.draw_text(img, (W_S - M - bw / 2, 62), 'WINDOW', 11, muted, anchor='mm', style=settings.B)
        draw.draw_text(img, (W_S - M - bw / 2, 82), w_txt, 14, txt, anchor='mm', style=settings.B)

        # Row 1: Unified 4-KPI glass bar
        ky, kh = 128, 96
        cyber.glass_panel(img, (M, ky, W_S - M, ky + kh), p, radius=22, fill=panel_fill, border_alpha=105)
        kpis = [
            ('MESSAGES', f'{stats["total"]:,}', f'{stats["span"]} window', p),
            ('SPEAKERS', f'{stats["people_count"]:,}', 'active voices', s),
            ('PEAK HOUR', f'{stats["peak_h"]:02d}:00', f'{stats["hours"][stats["peak_h"]]} msgs', a),
            ('PACE', f'{stats["pace"]}/hr', 'avg velocity', (255, 204, 72)),
        ]
        kw = IW / 4
        d = ImageDraw.Draw(img)
        for i, (kl, kv, sub, col) in enumerate(kpis):
            kx = M + int(i * kw) + 26
            if i:
                d.line([(M + int(i * kw), ky + 20), (M + int(i * kw), ky + kh - 20)], fill=(255, 255, 255, 26), width=1)
            d.ellipse((kx, ky + 19, kx + 8, ky + 27), fill=col + (255,))
            draw.draw_text(img, (kx + 14, ky + 14), kl, 12, muted, style=settings.B)
            draw.draw_text(img, (kx, ky + 38), kv, 28, txt, style=settings.B)
            draw.draw_text(img, (kx, ky + 71), sub, 12, muted)

        # Row 2: Executive AI Summary card (fixed balanced height with crisp 2-col or tight bullet grid)
        sy, sh = ky + kh + G, 232
        cyber.glass_panel(img, (M, sy, W_S - M, sy + sh), p, radius=22, fill=panel_fill, border_alpha=120, top_glow=True)
        mood_lines = _wrap(mood, 21, IW - 56, max_lines=2, style=settings.B)
        cy = sy + 20
        for ln in mood_lines:
            draw.draw_text(img, (M + 26, cy), ln, 21, txt, style=settings.B)
            cy += 27
        d = ImageDraw.Draw(img)
        d.line([(M + 26, cy + 4), (W_S - M - 26, cy + 4)], fill=p + (55,), width=1)
        cy += 14

        # Place up to 4 bullets cleanly in 2 columns (2x2 grid!) so the summary reads effortlessly
        b_col_w = (IW - 52 - 24) // 2
        shown_bullets = bullets[:4]
        for idx, btext in enumerate(shown_bullets):
            col_i = idx % 2
            row_i = idx // 2
            bx = M + 26 + col_i * (b_col_w + 24)
            by = cy + row_i * 48
            accent = accent_seq[idx % len(accent_seq)]
            d = ImageDraw.Draw(img)
            d.rounded_rectangle((bx, by + 4, bx + 5, by + 34), radius=2, fill=accent + (255,))
            for j, bl in enumerate(_wrap(btext, 16, b_col_w - 18, max_lines=2)):
                draw.draw_text(img, (bx + 15, by + j * 20), bl, 16, txt if j == 0 else muted)

        # Highlight moment pill pinned cleanly at bottom of recap card
        if moment:
            m_txt = draw._fit(f'🏆  {moment}', draw._font(15), IW - 82)
            d = ImageDraw.Draw(img)
            d.rounded_rectangle((M + 26, sy + sh - 46, W_S - M - 26, sy + sh - 14), radius=14,
                                fill=s + (28,), outline=s + (135,), width=1)
            draw.draw_text(img, (M + 42, sy + sh - 30), m_txt, 15, txt, anchor='lm')

        # Row 3: 2-Column Visual Row — Smooth 24H Spline Curve (left 56%) + 3D Content Mix Donut (right 44%)
        vy, vh = sy + sh + G, 266
        vlw = int(IW * 0.56) - G // 2
        vrw = IW - vlw - G
        cyber.glass_panel(img, (M, vy, M + vlw, vy + vh), p, radius=22, fill=panel_fill, border_alpha=105, top_glow=True)
        draw.draw_text(img, (M + 26, vy + 20), '24H ACTIVITY FLOW', 14, muted, style=settings.B)
        draw.draw_text(img, (M + vlw - 26, vy + 20), f'Peak {stats["peak_h"]:02d}:00', 14, p, anchor='ra', style=settings.B)
        cyber.spline_area(img, (M + 48, vy + 66, M + vlw - 24, vy + vh - 40), stats['hours'], p, (255, 208, 72),
                          text_color=txt, muted_color=muted, draw_text_fn=draw.draw_text)
        for mark_h in (0, 6, 12, 18, 23):
            mx = M + 48 + (vlw - 72) * mark_h / 23
            draw.draw_text(img, (mx, vy + vh - 26), f'{mark_h:02d}', 12, muted, anchor='ma')

        vrx = M + vlw + G
        cyber.glass_panel(img, (vrx, vy, vrx + vrw, vy + vh), s, radius=22, fill=panel_fill, border_alpha=105, top_glow=True)
        draw.draw_text(img, (vrx + 26, vy + 20), 'CONTENT MIX (3D)', 14, muted, style=settings.B)
        mix_items = stats['mix'] or [('Text', stats['total'])]
        mix_vals = [v for _, v in mix_items]
        mix_cols = [p, s, a, (182, 112, 255), (255, 208, 72)]
        d3 = cyber.donut_3d(mix_vals, mix_cols, width=204, height=182, depth=26, inner_ratio=0.52, tilt=0.68)
        img.alpha_composite(d3, (vrx + 14, vy + 58))
        draw.draw_text(img, (vrx + 116, vy + 132), str(stats['total']), 26, txt, anchor='mm', style=settings.B)
        draw.draw_text(img, (vrx + 116, vy + 154), 'MSGS', 11, p, anchor='mm', style=settings.B)
        tot = max(1, stats['total'])
        for i, (ml, mv) in enumerate(mix_items[:5]):
            ly = vy + 62 + i * 36
            c = mix_cols[i % len(mix_cols)]
            d = ImageDraw.Draw(img)
            d.rounded_rectangle((vrx + 228, ly + 4, vrx + 240, ly + 16), radius=3, fill=c + (255,))
            pct = round(100 * mv / tot)
            draw.draw_text(img, (vrx + 248, ly), ml, 15, txt, style=settings.B)
            draw.draw_text(img, (vrx + vrw - 22, ly), f'{pct}%', 15, c, anchor='ra', style=settings.B)

        # Row 4: Top Contributors 3D bars (left 60%) + Trending Topics & Insights (right 40%)
        by, bh = vy + vh + G, H_S - (vy + vh + G) - 38
        blw = int(IW * 0.60) - G // 2
        brw = IW - blw - G
        cyber.glass_panel(img, (M, by, M + blw, by + bh), p, radius=22, fill=panel_fill, border_alpha=105)
        draw.draw_text(img, (M + 26, by + 18), 'TOP CONTRIBUTORS (3D)', 14, muted, style=settings.B)
        peak_c = stats['top_people'][0][1] if stats['top_people'] else 1
        for i, (who, cnt) in enumerate(stats['top_people'][:4]):
            col = accent_seq[i % len(accent_seq)]
            cy = by + 68 + i * 44
            av_raw = avatars.get(who)
            photo = None
            if av_raw:
                try:
                    photo = draw.avatar_image(av_raw, 34, True)
                except Exception:
                    photo = None
            d = ImageDraw.Draw(img)
            ax = M + 26
            if photo is not None:
                d.ellipse((ax - 2, cy - 19, ax + 36, cy + 19), outline=col + (255,), width=2)
                img.paste(photo, (ax, cy - 17), photo)
            else:
                d.ellipse((ax, cy - 17, ax + 34, cy + 17), fill=(26, 32, 56, 255), outline=col + (255,), width=2)
                draw.draw_text(img, (ax + 17, cy), (who[:1] or '?').upper(), 16, col, anchor='mm', style=settings.B)
            draw.draw_text(img, (ax + 46, cy), draw._fit(who, draw._font(17), 148), 17, txt,
                           anchor='lm', style=settings.B if i == 0 else 0)
            bx0, bx1 = ax + 206, M + blw - 94
            d.rounded_rectangle((bx0, cy - 8, bx1, cy + 8), radius=5, fill=(22, 26, 46, 255))
            bw_bar = max(10, int((bx1 - bx0) * cnt / max(1, peak_c)))
            cyber.extruded_bar_3d(img, (bx0, cy - 8, bx0 + bw_bar, cy + 8), col, cyber.lerp_color(col, txt, 0.3), depth=5, radius=5)
            pct = round(100 * cnt / tot)
            draw.draw_text(img, (M + blw - 24, cy), f'{cnt} ({pct}%)', 14, col, anchor='rm', style=settings.B)

        # Right card: Trending Topics pill cloud
        brx = M + blw + G
        cyber.glass_panel(img, (brx, by, brx + brw, by + bh), a, radius=22, fill=panel_fill, border_alpha=105)
        draw.draw_text(img, (brx + 26, by + 18), 'TRENDING TOPICS', 14, muted, style=settings.B)
        px, py = brx + 26, by + 56
        for i, topic in enumerate(stats['topics'][:8]):
            label = f'#{topic}'
            tw = int(_measure(label, 15, settings.B)) + 24
            if px + tw > brx + brw - 24:
                px = brx + 26
                py += 44
            if py + 34 > by + bh - 44:
                break
            col = accent_seq[i % len(accent_seq)]
            d = ImageDraw.Draw(img)
            d.rounded_rectangle((px, py, px + tw, py + 32), radius=16, fill=col + (30,), outline=col + (185,), width=1)
            draw.draw_text(img, (px + tw / 2, py + 16), label, 15, txt, anchor='mm', style=settings.B)
            px += tw + 10
        draw.draw_text(img, (brx + 26, by + bh - 26),
                       f'Template: {theme_name}  ·  {stats["total"]} msgs', 12, muted, anchor='lm')

        cyber.save_photo(img, path, quality=92)
    return path


def _build_caption(chat_title, stats, mood, bullets, moment):
    """Build a compact premium Telegram caption strictly under 1024 chars."""
    head = ui.heading(f'📊 {html.escape(links.visible_text((chat_title or "Chat Recap")[:55]), False)}')
    tldr = ui.code_block(links.safe_cut(mood, 170))
    lines = [f'✦ {html.escape(links.visible_text(b), False)}' for b in bullets[:4]]
    if moment:
        lines.append(f'🏆 <tg-spoiler>{html.escape(links.visible_text(moment), False)}</tg-spoiler>')
    meta = f'<i><tg-spoiler>{stats["total"]} msgs · {stats["people_count"]} speakers · {stats["span"]} · peak {stats["peak_h"]:02d}:00</tg-spoiler></i>'
    body = '<blockquote expandable>' + '\n'.join(lines) + '</blockquote>'
    cap_html = f'{head}\n{tldr}\n{body}\n{meta}'
    if ui.visible_length(cap_html) > 1000:
        short_lines = [f'✦ {html.escape(links.safe_cut(links.visible_text(b), 95), False)}' for b in bullets[:3]]
        cap_html = f'{head}\n{ui.code_block(links.safe_cut(mood, 130))}\n<blockquote expandable>' + '\n'.join(short_lines) + f'</blockquote>\n{meta}'
    return markup.parse(cap_html)


async def csum_cmd(ev):
    """.c sum [theme] [count]: AI recap + 3D infographic card for recent chat messages."""
    theme, count = _parse_args(ui.arg_of(ev))
    reply = await ev.get_reply_message()
    if reply:
        count = max(count, 250)

    async def job():
        where = {'min_id': reply.id - 1} if reply else {}
        msgs = [
            m async for m in state.client.iter_messages(
                ev.chat_id, limit=count, offset_id=ev.id, wait_time=pacing.scan_wait(), **where,
            )
            if not m.action and (m.raw_text or m.media) and not (m.raw_text or '').startswith(('.c sum', '.sum'))
        ]
        if not msgs:
            return await ui.say(ev, ui.card('Nothing to summarise'), 6)
        msgs.reverse()

        zone = activity.local_zone()
        stats = _extract_stats(msgs, zone)

        # Fetch top-5 speaker avatars & generate AI summary in parallel
        async def get_avatars():
            out = {}
            for who, _ in stats['top_people']:
                user = stats['sender_obj'].get(who)
                if user is not None:
                    out[who] = await activity.avatar_bytes(user)
            return out

        recap_task = asyncio.ensure_future(asyncio.to_thread(_ai_recap, msgs, stats))
        avatars = await get_avatars()
        mood, bullets, moment = await recap_task

        chat = await ev.get_chat()
        chat_title = ui.display_name(chat) if chat else 'Group Chat'

        tmp = tempfile.mkdtemp()
        try:
            path = await asyncio.to_thread(
                render_card, chat_title, stats, avatars, mood, bullets, moment, theme, tmp + '/csum.jpg',
            )
            plain, entities = _build_caption(chat_title, stats, mood, bullets, moment)
            await ev.delete()
            await state.client.send_file(
                ev.chat_id, path, caption=plain, formatting_entities=entities,
                reply_to=reply.id if reply else None, force_document=False,
            )
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    await ui.with_progress(ev, 'Drawing chart', job())


COMMANDS = [
    Command(
        ('c sum',), csum_cmd, '.c sum [theme] [count]',
        'AI chat recap with 3D infographic & charts', 'Activity and charts',
        guide='.c sum 200  ·  .c sum aurora 150  ·  reply to start message',
    ),
]
