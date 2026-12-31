"""Maximalist cyberpunk visual graphics engine for `.c` commands.

Every subcommand gets its own unique high-contrast theme, layout grid, box geometry,
and visual hierarchy tailored to its content type:
- `active`   : Leaderboard Matrix (rank chips, glowing avatar rings, neon gradient power bars)
- `inactive` : Ghost Radar Audit (split active/silent ratio bar + multi-column silent roster box)
- `sticker`  : Sticker Armory (square chamfered thumbnail frames + magenta/violet deck bars)
- `emoji`    : Glyph Scanner (dot-matrix grid + acid-gold frequency spectrum bars)
- `report`   : Pulse Telemetry (vertical neon columns, peak marker, KPI header boxes)
- `growth`   : Expansion Vector (mint/cyan columns + trend polyline overlay + total joins hero box)
- `today`    : 24H Cycle HUD (dual-ring cyber donut + radial ticks + 4 stacked HUD legend cards)

All graphics are saved as crisp optimized JPEGs so Telegram renders them as standard photo previews.
"""
import io
from functools import lru_cache
from PIL import Image, ImageDraw, ImageFont

from bot.charts import cyber
from bot.core import settings
from bot.quotes import bidi, fonts

WIDTH = 1040
COLOR_EMOJI = ('/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf', '/usr/share/fonts/noto/NotoColorEmoji.ttf')
EMOJI = 'emoji'
JOINERS = ('\u200d', '\ufe0f')


def _font(size):
    return fonts.font(fonts.face(0), size)


def _fit(text, font, width):
    if font.getlength(text) <= width:
        return text
    while text and font.getlength(text + '…') > width:
        text = text[:-1]
    return text + '…'


def is_emoji_start(c, nxt):
    o = ord(c)
    if o >= 0x1F000 or nxt == '\ufe0f':
        return True
    if 0x2600 <= o <= 0x27BF or 0x2B00 <= o <= 0x2BFF:
        return not fonts.has(fonts.face(0), c)
    return False


def text_runs(text, style=0):
    runs = []
    for i, c in enumerate(text):
        nxt = text[i + 1] if i + 1 < len(text) else ''
        in_emoji = bool(runs) and runs[-1][1] == EMOJI
        if is_emoji_start(c, nxt) or (c in JOINERS and in_emoji) or (0x1F3FB <= ord(c) <= 0x1F3FF and in_emoji):
            if in_emoji:
                runs[-1][0] += c
            else:
                runs.append([c, EMOJI])
            continue
        # A space stays with the Arabic run before it, so the words keep their right-to-left order
        if (c == ' ' and runs and fonts.strong_rtl(nxt) and fonts.strong_rtl(runs[-1][0][-1])
                and fonts.has(runs[-1][1], c)):
            runs[-1][0] += c
            continue
        ch, _, path = fonts.pick(c, style)
        if not ch:
            continue
        if runs and runs[-1][1] == path:
            runs[-1][0] += ch
        else:
            runs.append([ch, path])
    marked = [['e' if path == EMOJI else 't', piece, path] for piece, path in runs]
    return [(piece, path) for _, piece, path in bidi.visual(marked, bidi.strong(text) or 'L')]


@lru_cache(None)
def _color_font():
    for path in COLOR_EMOJI:
        try:
            return ImageFont.truetype(path, 109)
        except OSError:
            continue
    return None


@lru_cache(maxsize=512)
def emoji_glyph(text, height):
    font = _color_font()
    if font is None:
        return None
    canvas = Image.new('RGBA', (300, 300), (0, 0, 0, 0))
    ImageDraw.Draw(canvas).text((20, 20), text, font=font, embedded_color=True)
    box = canvas.getbbox()
    if not box:
        return None
    glyph = canvas.crop(box)
    width = max(1, round(glyph.width * height / glyph.height))
    return glyph.resize((width, height), Image.LANCZOS)


def draw_text(canvas, xy, text, size, fill, anchor='la', style=0):
    d = ImageDraw.Draw(canvas)
    x, y = xy
    parts = []
    for piece, path in text_runs(text, style):
        if path == EMOJI:
            glyph = emoji_glyph(piece, int(size * 1.2))
            if glyph is not None:
                parts.append(('image', glyph, glyph.width + 3, None))
            continue
        font = fonts.font(path, size)
        parts.append(('text', piece, font.getlength(piece), font))
    total = sum(part[2] for part in parts)
    if anchor[0] == 'm':
        x -= total / 2
    elif anchor[0] == 'r':
        x -= total
    # Every font sits on the main font's baseline. Aligning by each font's own top or middle
    # pushes fallback scripts (Arabic, Thai, Tibetan) lower than the Latin text beside them.
    ascent, descent = _font(size).getmetrics()
    cap = -_font(size).getbbox('H', anchor='ls')[1]
    baseline = y + {'a': ascent, 'm': (ascent - descent) / 2, 't': cap, 'b': -descent}.get(anchor[1], 0)
    for kind, value, width, font in parts:
        if kind == 'image':
            top = y - value.height / 2 if 'm' in anchor[1] else y
            canvas.paste(value, (int(x), int(top)), value)
        else:
            d.text((x, baseline), value, font=font, fill=fill, anchor='ls')
        x += width
    return total


def avatar_image(raw, size, round_=True):
    img = Image.open(io.BytesIO(raw)).convert('RGBA')
    side = min(img.size)
    left, top = (img.width - side) // 2, (img.height - side) // 2
    img = img.crop((left, top, left + side, top + side)).resize((size, size), Image.LANCZOS)
    if round_:
        mask = Image.new('L', (size * 4, size * 4), 0)
        ImageDraw.Draw(mask).ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=255)
        img.putalpha(mask.resize((size, size), Image.LANCZOS))
    return img


def _header(img, title, theme_name, stat_label='', stat_value=''):
    """Shared maximalist cyberpunk top HUD header with distinct theme tag and optional KPI chip."""
    theme = cyber.THEMES.get(theme_name, cyber.THEMES['active'])
    p, s = theme['primary'], theme['secondary']
    d = ImageDraw.Draw(img)

    # Top hazard accent bar
    cyber.hazard_strip(img, 42, 34, 150, 44, s, step=14)
    draw_text(img, (164, 30), theme['tag'], 19, p, style=settings.B)
    head_w = WIDTH - 84 - (200 if stat_value else 0)
    draw_text(img, (42, 56), _fit(title.upper(), _font(36), head_w), 36, cyber.TEXT, style=settings.B)

    if stat_value:
        chip = (WIDTH - 230, 32, WIDTH - 42, 102)
        cyber.chamfer_panel(img, chip, s, cut=12, fill=(14, 16, 36, 235), width=2, blur=5)
        draw_text(img, ((chip[0] + chip[2]) / 2, 46), stat_label.upper(), 14, cyber.MUTED, anchor='ma', style=settings.B)
        draw_text(img, ((chip[0] + chip[2]) / 2, 66), stat_value, 28, p, anchor='ma', style=settings.B)

    d.line([(42, 114), (WIDTH - 42, 114)], fill=p + (140,), width=2)
    d.rectangle((42, 112, 160, 116), fill=s + (255,))
    return 134


def _footer_bar(img, text, theme_name):
    theme = cyber.THEMES.get(theme_name, cyber.THEMES['active'])
    h = img.height
    d = ImageDraw.Draw(img)
    d.line([(42, h - 52), (WIDTH - 42, h - 52)], fill=theme['primary'] + (80,), width=1)
    draw_text(img, (42, h - 38), _fit(text, _font(17), WIDTH - 84), 17, cyber.MUTED)


def _draw_podium(img, labels, values, avatars, round_images, y_top, theme_name):
    """3D-style top-3 cyber podium (#2 left, #1 center tallest, #3 right) with glowing pedestals."""
    t = cyber.THEMES.get(theme_name, cyber.THEMES['active'])
    p, s = t['primary'], t['secondary']
    medals = (
        (0, (255, 214, 64), 1, 108),   # #1 center, tallest
        (1, (212, 226, 246), 0, 78),   # #2 left
        (2, (242, 152, 86), 2, 58),    # #3 right
    )
    count = min(3, len(labels))
    if count < 2:
        return y_top
    panel_h = 248
    cyber.chamfer_panel(img, (42, y_top, WIDTH - 42, y_top + panel_h), p, cut=16, fill=(8, 12, 28, 228), width=2, blur=7)
    draw_text(img, (68, y_top + 14), '★ TOP 3 PODIUM', 16, s, style=settings.B)

    total = max(1, sum(values))
    slot_w = 246
    cx_base = WIDTH / 2
    positions = {0: cx_base - slot_w - 22, 1: cx_base, 2: cx_base + slot_w + 22}
    base_y = y_top + panel_h - 18

    d = ImageDraw.Draw(img)
    for idx, col, slot, ped_h in medals:
        if idx >= count:
            continue
        cx = positions[slot]
        pw = 186 if idx == 0 else 166
        x0, x1 = int(cx - pw / 2), int(cx + pw / 2)
        py0 = base_y - ped_h

        # 3D pedestal prism
        bot_c = cyber.lerp_color(col, (8, 10, 22), 0.72)
        top_c = cyber.lerp_color(col, (16, 20, 42), 0.42)
        cyber.extruded_column_3d(img, (x0, py0, x1, base_y), top_c, bot_c, depth_x=12, depth_y=8, highlight=(idx == 0))

        # Rank & score inside pedestal
        draw_text(img, (cx, py0 + 22), f'#{idx + 1}', 24 if idx == 0 else 20, col, anchor='mm', style=settings.B)
        share = round(100 * values[idx] / total)
        draw_text(img, (cx, py0 + 46 if idx == 0 else py0 + 42), f'{values[idx]:,} ({share}%)',
                  15, cyber.TEXT, anchor='mm', style=settings.B)

        # Avatar / glyph hovering above pedestal
        ay = py0 - 46
        r = 34 if idx == 0 else 28
        photo = None
        if avatars and idx < len(avatars) and avatars[idx]:
            try:
                photo = avatar_image(avatars[idx], r * 2, round_images)
            except Exception:
                photo = None
        d = ImageDraw.Draw(img)
        if photo is not None:
            if round_images:
                d.ellipse((cx - r - 4, ay - r - 4, cx + r + 4, ay + r + 4), outline=col + (255,), width=3)
            else:
                d.rectangle((cx - r - 4, ay - r - 4, cx + r + 4, ay + r + 4), outline=col + (255,), width=3)
            img.paste(photo, (int(cx - r), int(ay - r)), photo)
        else:
            d.ellipse((cx - r, ay - r, cx + r, ay + r), fill=(24, 30, 56, 255), outline=col + (255,), width=3)
            glyph = labels[idx][:2] if theme_name == 'emoji' else (labels[idx][:1] or '?').upper()
            draw_text(img, (cx, ay), glyph, 28 if theme_name == 'emoji' else 26, col, anchor='mm', style=settings.B)
        # Crown / star tag above #1
        if idx == 0:
            draw_text(img, (cx, ay - r - 18), '👑', 22, col, anchor='mm')
        # Name pill at bottom edge of pedestal if room
        if ped_h >= 78:
            draw_text(img, (cx, base_y - 16), _fit(labels[idx], _font(15), pw - 18), 15, cyber.TEXT, anchor='mm', style=settings.B)
        else:
            draw_text(img, (cx, ay - r - 15), _fit(labels[idx], _font(14), pw), 14, cyber.MUTED, anchor='mm')

    return y_top + panel_h + 20


def _draw_inactive_radar(title, labels, values, path, footer):
    """Dedicated Ghost Radar UI for `.c inactive` with 3D engagement speedometer arc gauge."""
    posted = values[0] if len(values) > 0 else 0
    silent = values[1] if len(values) > 1 else 0
    total = max(1, posted + silent)
    silent_pct = round(100 * silent / total)
    posted_pct = 100 - silent_pct

    roster_lines = footer or ['Everyone posted recently']
    roster_h = max(110, 52 + len(roster_lines) * 32)
    height = 134 + 92 + 286 + 24 + roster_h + 76

    theme = cyber.THEMES['inactive']
    p, s, a = theme['primary'], theme['secondary'], theme['accent']
    img = cyber.backdrop(WIDTH, height, 'inactive', grid_step=36)
    cyber.hud_frame(img, 'inactive')
    y = _header(img, title, 'inactive', 'ENGAGED', f'{posted_pct}%')

    # 3-KPI strip
    kpis = [('MEMBERS', f'{total:,}', cyber.TEXT), ('ACTIVE', f'{posted:,}', a), ('SILENT', f'{silent:,}', p)]
    kw = (WIDTH - 84 - 36) // 3
    for idx, (kl, kv, kc) in enumerate(kpis):
        kx = 42 + idx * (kw + 18)
        cyber.chamfer_panel(img, (kx, y, kx + kw, y + 72), kc if idx else s, cut=12, fill=cyber.PANEL_ALT, width=2, blur=5)
        draw_text(img, (kx + 18, y + 14), kl, 14, cyber.MUTED, style=settings.B)
        draw_text(img, (kx + kw - 18, y + 40), kv, 29, kc, anchor='rm', style=settings.B)
    y += 94

    # Dual panel: left semi-circular speedometer arc gauge + right 3D split bar breakdown
    cyber.chamfer_panel(img, (42, y, WIDTH - 42, y + 266), p, cut=18)
    gauge_cx, gauge_cy = 266, y + 196
    cyber.gauge_arc(img, (gauge_cx, gauge_cy), 124, posted / total, a, p, c_accent=s, thickness=26)
    draw_text(img, (gauge_cx, gauge_cy - 36), f'{posted_pct}%', 44, a, anchor='mm', style=settings.B)
    draw_text(img, (gauge_cx, gauge_cy + 4), 'ACTIVE RATE', 14, cyber.MUTED, anchor='mm', style=settings.B)
    draw_text(img, (gauge_cx - 124, gauge_cy + 26), '0%', 13, cyber.MUTED, anchor='ma')
    draw_text(img, (gauge_cx + 124, gauge_cy + 26), '100%', 13, cyber.MUTED, anchor='ma')

    rx, rw = 472, WIDTH - 472 - 72
    draw_text(img, (rx, y + 26), 'PARTICIPATION SPLIT', 18, s, style=settings.B)
    draw_text(img, (rx, y + 66), f'ACTIVE · {posted:,} ({posted_pct}%)', 19, a, style=settings.B)
    track = (rx, y + 98, rx + rw, y + 124)
    tw = track[2] - track[0]
    ImageDraw.Draw(img).rounded_rectangle(track, radius=8, fill=(24, 18, 38, 255))
    pw = max(10, int(tw * posted / total)) if posted else 0
    if pw:
        cyber.extruded_bar_3d(img, (track[0], track[1], track[0] + pw, track[3]), a, (0, 185, 228), depth=6, radius=8)

    draw_text(img, (rx, y + 144), f'SILENT · {silent:,} ({silent_pct}%)', 19, p, style=settings.B)
    track2 = (rx, y + 176, rx + rw, y + 202)
    ImageDraw.Draw(img).rounded_rectangle(track2, radius=8, fill=(24, 18, 38, 255))
    sw = max(10, int(tw * silent / total)) if silent else 0
    if sw:
        cyber.extruded_bar_3d(img, (track2[0], track2[1], track2[0] + sw, track2[3]), p, s, depth=6, radius=8)

    ratio_txt = f'1 IN {round(total / silent, 1)} MEMBERS SILENT' if silent else '100% FULL PARTICIPATION'
    draw_text(img, (rx, y + 224), ratio_txt, 15, cyber.MUTED, style=settings.B)
    y += 290

    # Silent roster chamfered deck
    cyber.chamfer_panel(img, (42, y, WIDTH - 42, y + roster_h), s, cut=16, fill=cyber.PANEL_ALT)
    draw_text(img, (68, y + 16), f'SILENT ROSTER ({silent:,})', 18, s, style=settings.B)
    ry = y + 52
    for line in roster_lines:
        draw_text(img, (68, ry), _fit(line, _font(21), WIDTH - 136), 21, cyber.TEXT)
        ry += 30

    _footer_bar(img, f'{posted:,} active · {silent:,} silent · {posted_pct}% participation', 'inactive')
    return cyber.save_photo(img, path)


def bars(title, labels, values, path, footer=(), avatars=None, round_images=True, theme='active'):
    """Maximalist 3D horizontal bar leaderboard with top-3 cyber podium for active/sticker/emoji charts."""
    with fonts.DRAW_LOCK:
        if theme == 'inactive':
            return _draw_inactive_radar(title, labels, values, path, list(footer))

        t = cyber.THEMES.get(theme, cyber.THEMES['active'])
        p, s, a = t['primary'], t['secondary'], t['accent']
        total = sum(values)
        peak = max(values) if values and max(values) > 0 else 1
        top_share = round(100 * peak / max(1, total))
        avg_val = round(total / max(1, len(values)))
        show_podium = len(labels) >= 3 and theme in ('active', 'sticker', 'emoji')
        podium_space = 268 if show_podium else 0

        row_h = 72 if theme in ('active', 'sticker') else 62
        top = 228 + podium_space
        foot_h = (30 * len(footer) + 26) if footer else 0
        height = top + row_h * max(1, len(labels)) + foot_h + 74

        img = cyber.backdrop(WIDTH, height, theme, grid_step=38, dot_mode=(theme == 'emoji'))
        cyber.hud_frame(img, theme)
        _header(img, title, theme, 'TOTAL', f'{total:,}')

        # 3-card KPI header deck
        kpis = [('TOP SHARE', f'{top_share}%', s), ('LEADER', f'{peak:,}', p), ('AVERAGE', f'{avg_val:,}', a)]
        kw = (WIDTH - 84 - 36) // 3
        ky = 136
        for idx, (kl, kv, kc) in enumerate(kpis):
            kx = 42 + idx * (kw + 18)
            cyber.chamfer_panel(img, (kx, ky, kx + kw, ky + 72), kc, cut=12, fill=cyber.PANEL_ALT, width=2, blur=5)
            draw_text(img, (kx + 18, ky + 14), kl, 14, cyber.MUTED, style=settings.B)
            draw_text(img, (kx + kw - 18, ky + 40), kv, 29, kc, anchor='rm', style=settings.B)

        if show_podium:
            _draw_podium(img, labels, values, avatars, round_images, 224, theme)

        d = ImageDraw.Draw(img)
        label_x = 114
        img_size = 46 if theme == 'active' else 48
        if avatars:
            label_x = 114 + img_size + 14
        name_w = 235 if theme in ('sticker', 'emoji') else 278
        bar_x = label_x + name_w + 18
        bar_max = WIDTH - bar_x - 144

        medals = ((255, 214, 64), (210, 224, 244), (242, 152, 86))
        for i, (label, value) in enumerate(zip(labels, values, strict=True)):
            y = top + i * row_h
            box = (42, y + 6, WIDTH - 42, y + row_h - 6)
            color = p if i == 0 else (s if i == 1 else (a if i == 2 else cyber.NEON_SEQ[i % len(cyber.NEON_SEQ)]))
            cyber.chamfer_panel(img, box, color, cut=11, fill=cyber.PANEL_FILL if i % 2 == 0 else cyber.PANEL_ALT,
                                width=2 if i < 3 else 1, blur=6, glow=(i < 3))

            chip_x0, chip_x1 = 56, 102
            cy = (box[1] + box[3]) // 2
            chip_fill = medals[i] + (255,) if i < 3 else (28, 34, 58, 255)
            d = ImageDraw.Draw(img)
            d.rounded_rectangle((chip_x0, cy - 17, chip_x1, cy + 17), radius=7, fill=chip_fill)
            rank_fg = cyber.DARK if i < 3 else color
            draw_text(img, ((chip_x0 + chip_x1) / 2, cy), f'{i + 1:02d}', 18, rank_fg, anchor='mm', style=settings.B)

            if avatars:
                ax = 114
                photo = None
                try:
                    photo = avatar_image(avatars[i], img_size, round_images) if avatars[i] else None
                except Exception:
                    photo = None
                if photo:
                    if round_images:
                        d.ellipse((ax - 3, cy - img_size // 2 - 3, ax + img_size + 3, cy + img_size // 2 + 3),
                                  outline=color + (255,), width=2)
                    else:
                        d.rectangle((ax - 3, cy - img_size // 2 - 3, ax + img_size + 3, cy + img_size // 2 + 3),
                                    outline=color + (255,), width=2)
                    img.paste(photo, (ax, cy - img_size // 2), photo)
                elif round_images:
                    d.ellipse((ax, cy - img_size // 2, ax + img_size, cy + img_size // 2), fill=(36, 40, 68, 255))

            lbl_size = 30 if theme == 'emoji' else 22
            draw_text(img, (label_x, cy), _fit(label, _font(lbl_size), name_w), lbl_size, cyber.TEXT,
                      anchor='lm', style=settings.B if i < 3 else 0)

            track_h = 20
            d.rounded_rectangle((bar_x, cy - track_h // 2, bar_x + bar_max, cy + track_h // 2),
                                radius=6, fill=(18, 22, 42, 255))
            bw = max(10, int(bar_max * value / peak)) if value else 0
            if bw:
                cyber.extruded_bar_3d(
                    img, (bar_x, cy - track_h // 2, bar_x + bw, cy + track_h // 2),
                    color, cyber.lerp_color(color, cyber.TEXT, 0.34), depth=7, radius=6,
                )

            share = round(100 * value / max(1, total))
            draw_text(img, (WIDTH - 62, cy - 8), f'{value:,}', 21, color, anchor='rm', style=settings.B)
            draw_text(img, (WIDTH - 62, cy + 12), f'{share}%', 14, cyber.MUTED, anchor='rm')

        if footer:
            fy = top + row_h * len(labels) + 14
            for line in footer:
                draw_text(img, (48, fy), _fit(line, _font(19), WIDTH - 96), 19, cyber.MUTED)
                fy += 28

        gap = (values[0] - values[1]) if len(values) >= 2 else values[0] if values else 0
        _footer_bar(img, f'Top {len(labels)} entries · lead margin +{gap:,} · avg {avg_val:,}', theme)
        return cyber.save_photo(img, path)


def _label_font(labels, slot):
    if not labels:
        return 18, 1
    for size in (18, 16, 14, 12):
        font = _font(size)
        if max(font.getlength(label) for label in labels) <= slot - 4:
            return size, 1
    font = _font(12)
    widest = max(font.getlength(label) for label in labels)
    return 12, max(1, -(-int(widest + 6) // int(slot)))


def columns(title, labels, values, path, note='', theme='report'):
    """Maximalist 3D isometric vertical column telemetry (`report` pulse spectrum vs `growth` expansion vector)."""
    with fonts.DRAW_LOCK:
        t = cyber.THEMES.get(theme, cyber.THEMES['report'])
        p, s, a = t['primary'], t['secondary'], t['accent']
        total = sum(values)
        peak = max(values) if values and max(values) > 0 else 1
        avg = round(total / max(1, len(values)))
        peak_idx = values.index(max(values)) if values else 0
        peak_label = labels[peak_idx] if labels else '-'

        height = 735
        img = cyber.backdrop(WIDTH, height, theme, grid_step=40)
        cyber.hud_frame(img, theme)
        _header(img, title, theme, 'TOTAL', f'{total:,}')

        delta = values[-1] - values[0] if len(values) >= 2 else 0
        trend = f'+{delta:,}' if delta > 0 else f'{delta:,}'
        kpis = [('PEAK', f'{peak:,}', s), ('PEAK DAY', peak_label, p), ('AVG/DAY', f'{avg:,}', a),
                ('TREND', trend, s if delta >= 0 else (255, 92, 118))]
        kw = (WIDTH - 84 - 54) // 4
        ky = 136
        for idx, (kl, kv, kc) in enumerate(kpis):
            kx = 42 + idx * (kw + 18)
            cyber.chamfer_panel(img, (kx, ky, kx + kw, ky + 76), kc, cut=12, fill=cyber.PANEL_ALT, width=2, blur=5)
            draw_text(img, (kx + 16, ky + 14), kl, 13, cyber.MUTED, style=settings.B)
            draw_text(img, (kx + kw - 16, ky + 42), _fit(kv, _font(26), kw - 28), 26, kc, anchor='rm', style=settings.B)

        # 3D Isometric Plot container panel
        plot_box = (42, 232, WIDTH - 42, 650)
        cyber.chamfer_panel(img, plot_box, p, cut=16, fill=(6, 10, 24, 220), width=2, blur=6)
        left, right, top, base = 88, WIDTH - 80, 296, 586
        plot_h = base - top
        d = ImageDraw.Draw(img)

        # Horizontal dashed gridlines
        for step in range(5):
            gy = top + int(plot_h * step / 4)
            for gx in range(left, right, 16):
                d.line([(gx, gy), (min(right, gx + 8), gy)], fill=p + (45,), width=1)
            val_lbl = str(round(peak * (4 - step) / 4))
            draw_text(img, (left - 12, gy), val_lbl, 14, cyber.MUTED, anchor='rm')

        # Average dashed line + tag
        if avg > 0:
            avg_y = base - int(plot_h * avg / peak)
            for gx in range(left, right, 12):
                d.line([(gx, avg_y), (min(right, gx + 6), avg_y)], fill=a + (155,), width=2)
            draw_text(img, (right, avg_y - 8), f'AVG {avg}', 12, a, anchor='rb', style=settings.B)

        n = max(1, len(labels))
        slot = (right - left) / n
        bar_w = max(10, int(slot * 0.48))
        depth_x = max(5, min(11, int(bar_w * 0.34)))
        depth_y = max(4, min(9, int(bar_w * 0.28)))
        label_size, step = _label_font(labels, slot)
        centers = []

        for i, (label, value) in enumerate(zip(labels, values, strict=True)):
            cx = left + i * slot + slot / 2 - depth_x / 3
            x0 = cx - bar_w / 2
            x1 = cx + bar_w / 2
            h = int(plot_h * value / peak) if value else 0
            is_peak = (value == peak and value > 0)
            c_top = s if is_peak else p
            c_bot = cyber.lerp_color(a if is_peak else s, (12, 20, 48), 0.38)
            if h > 2:
                cyber.extruded_column_3d(
                    img, (x0, base - h, x1, base), c_top, c_bot,
                    depth_x=depth_x, depth_y=depth_y, highlight=is_peak,
                )
            centers.append((cx + depth_x / 2, base - h - depth_y))
            val_y = base - h - depth_y - 6
            if is_peak:
                # Floating peak beacon pill
                tag = f'★ {value}'
                draw_text(img, (cx + depth_x / 2, val_y - 4), tag, 16, s, anchor='mb', style=settings.B)
            else:
                draw_text(img, (cx + depth_x / 2, val_y), str(value), 15, cyber.TEXT, anchor='mb')
            if i % step == 0:
                draw_text(img, (cx, base + 14), label, label_size, cyber.TEXT if is_peak else cyber.MUTED, anchor='mt')

        # Glowing trendline overlay for BOTH report (subtle) and growth (bold + area wash)
        if len(centers) >= 2:
            if theme == 'growth':
                wash = Image.new('RGBA', img.size, (0, 0, 0, 0))
                poly = [(centers[0][0], base)] + centers + [(centers[-1][0], base)]
                ImageDraw.Draw(wash).polygon(poly, fill=a + (30,))
                img.alpha_composite(wash)
            d = ImageDraw.Draw(img)
            d.line(centers, fill=a + (245 if theme == 'growth' else 155,), width=3 if theme == 'growth' else 2)
            for cx, cy in centers:
                d.ellipse((cx - 4, cy - 4, cx + 4, cy + 4), fill=a + (255,), outline=cyber.DARK + (255,), width=1)

        d = ImageDraw.Draw(img)
        d.line([(left, base + 1), (right + 10, base + 1)], fill=p + (225,), width=2)
        _footer_bar(img, note or f'{len(labels)} periods · peak {peak_label} ({peak:,}) · avg {avg:,}', theme)
        return cyber.save_photo(img, path)


def donut(title, labels, values, path, note='', center=('', ''), theme='today', hours=None):
    """24H Cycle HUD: tilted 3D extruded donut with time-band modules and optional 24-hour rhythm strip."""
    total = sum(values) or 1
    peak_i = max(range(len(values)), key=lambda i: values[i]) if values else 0
    with fonts.DRAW_LOCK:
        t = cyber.THEMES.get(theme, cyber.THEMES['today'])
        p, s, a = t['primary'], t['secondary'], t['accent']
        extra_h = 152 if hours else 0
        height = 696 + extra_h
        img = cyber.backdrop(WIDTH, height, theme, grid_step=40)
        cyber.hud_frame(img, theme)
        big, caption = center
        _header(img, title, theme, caption or 'TOTAL', big or f'{total:,}')

        colors = [p, s, a, (168, 96, 255)]
        # Genuine 3D tilted extruded cylinder donut
        d3 = cyber.donut_3d(values, colors, width=426, height=346, depth=42, inner_ratio=0.52, tilt=0.66)
        # Soft ambient glow behind 3D donut
        halo = Image.new('RGBA', (426, 346), (0, 0, 0, 0))
        ImageDraw.Draw(halo).ellipse((42, 46, 384, 290), fill=p + (44,))
        img.alpha_composite(cyber._fast_blur(halo, 18), (44, 198))
        img.alpha_composite(d3, (44, 198))

        # Center floating KPI readout inside the 3D donut ring
        cx, cy = 44 + 213, 198 + 148
        if big:
            draw_text(img, (cx, cy - 10), big, 48, cyber.TEXT, anchor='mm', style=settings.B)
        if caption:
            draw_text(img, (cx, cy + 28), caption.upper(), 16, p, anchor='mm', style=settings.B)

        # 4 stacked chamfered HUD legend modules with peak badge
        lx, lw = 498, WIDTH - 498 - 42
        row_step = 108
        d = ImageDraw.Draw(img)
        for i, (label, value) in enumerate(zip(labels, values, strict=True)):
            ly = 166 + i * row_step
            c = colors[i % len(colors)]
            is_peak = (i == peak_i and value > 0)
            cyber.chamfer_panel(img, (lx, ly, lx + lw, ly + 92), c, cut=14,
                                fill=cyber.PANEL_ALT if is_peak else cyber.PANEL_FILL,
                                width=3 if is_peak else 2, blur=7 if is_peak else 4)
            d = ImageDraw.Draw(img)
            d.rectangle((lx + 14, ly + 18, lx + 24, ly + 74), fill=c + (255,))
            share = round(100 * value / total)
            lbl_tag = label.upper() + ('  ★' if is_peak else '')
            draw_text(img, (lx + 40, ly + 18), _fit(lbl_tag, _font(20), lw - 140), 20, cyber.TEXT, style=settings.B)
            draw_text(img, (lx + lw - 20, ly + 18), f'{share}%', 27, c, anchor='ra', style=settings.B)
            draw_text(img, (lx + 40, ly + 52), f'{value:,} messages', 17, cyber.MUTED)
            mb_x0, mb_x1 = lx + 200, lx + lw - 20
            if mb_x1 > mb_x0 + 20:
                d.rounded_rectangle((mb_x0, ly + 58, mb_x1, ly + 68), radius=4, fill=(24, 28, 52, 255))
                fw = int((mb_x1 - mb_x0) * value / total)
                if fw > 4:
                    cyber.gradient_bar(img, (mb_x0, ly + 58, mb_x0 + fw, ly + 68), c, cyber.TEXT, radius=4)

        # Optional 24-hour rhythm sparkline deck
        if hours:
            hy = 618
            peak_h = max(range(len(hours)), key=lambda h: hours[h])
            cyber.chamfer_panel(img, (42, hy, WIDTH - 42, hy + 132), a, cut=15, fill=cyber.PANEL_ALT, width=2, blur=5)
            draw_text(img, (68, hy + 14), 'HOURLY PULSE (00H–23H)', 16, p, style=settings.B)
            draw_text(img, (WIDTH - 68, hy + 14), f'PEAK {peak_h:02d}:00–{(peak_h + 1) % 24:02d}:00 ({hours[peak_h]})',
                      16, s, anchor='ra', style=settings.B)
            cyber.sparkline_bars(img, (68, hy + 44, WIDTH - 68, hy + 104), hours, cyber.lerp_color(cyber.DARK, p, 0.45), s, peak_h)
            for mark_h in (0, 4, 8, 12, 16, 20, 23):
                mx = 68 + (WIDTH - 136) * mark_h / 23
                draw_text(img, (mx, hy + 110), f'{mark_h:02d}h', 13, cyber.MUTED, anchor='ma')

        peak_name = labels[peak_i] if labels else '-'
        _footer_bar(img, note or f'Peak window: {peak_name} ({round(100 * values[peak_i] / total)}%) · {total:,} messages', theme)
        return cyber.save_photo(img, path)
