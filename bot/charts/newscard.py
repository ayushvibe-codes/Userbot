"""The .search news graphic: Dark Glassmorphism + Bento Grid 16:9 editorial briefing card.

Displays a bold lead story hero tile with ambient smudge glow alongside stacked
secondary headline tiles, adaptive headline typography, ghost editorial indices,
source pills, and crisp frosted glass borders.
"""
from PIL import Image, ImageChops, ImageDraw, ImageFilter

from bot.charts import draw
from bot.charts.palette import lerp_color
from bot.charts.panels import _linear_gradient, paste_over, save_photo
from bot.core import settings
from bot.quotes import fonts

WIDTH, HEIGHT, PAD = 1920, 1080, 44   # 16:9
BG_TOP, BG_BOT = (7, 9, 18), (11, 14, 30)
TEXT, MUTED = (245, 248, 255), (148, 160, 192)
GLASS_FILL = (15, 19, 35, 178)
ACCENTS = (
    (255, 76, 114),   # coral crimson (lead story)
    (56, 196, 255),   # electric sky
    (255, 196, 54),   # solar amber
    (52, 224, 162),   # mint emerald
    (174, 128, 255),  # soft violet
)


def _cut(text, size, width, style=0):
    font = fonts.font(fonts.face(style), size)
    return draw._fit(text, font, width)


def _wrap(text, size, width, max_lines, style=None):
    """Wrap text into up to max_lines; truncates the last line with … only if words remain."""
    st = settings.B if style is None else style
    font = fonts.font(fonts.face(st), size)
    words, out = (text or '').split(), []
    if not words:
        return ['']
    while words and len(out) < max_lines:
        line = words.pop(0)
        while words and font.getlength(f'{line} {words[0]}') <= width:
            line += ' ' + words.pop(0)
        if len(out) == max_lines - 1 and words:
            line = ' '.join([line, *words])
            words = []
        out.append(_cut(line, size, width, st))
    return out


def _rounded_mask(size, radius):
    w, h = size
    mask = Image.new('L', (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w - 1, h - 1), radius=min(radius, w // 2, h // 2), fill=255)
    return mask


def _backdrop():
    """Deep obsidian canvas with multi-hue ambient smudge blobs and faint dot-grid."""
    canvas = _linear_gradient(WIDTH, HEIGHT, BG_TOP, BG_BOT, vertical=True)

    # 1/8-res editorial aurora smudge (super fast, dreamy liquid glass glow)
    gw, gh = WIDTH // 8, HEIGHT // 8
    aura = Image.new('RGBA', (gw, gh), (0, 0, 0, 0))
    ad = ImageDraw.Draw(aura)
    ad.ellipse((-40, -35, 130, 95), fill=ACCENTS[0] + (88,))
    ad.ellipse((gw - 120, -30, gw + 40, 85), fill=ACCENTS[1] + (70,))
    ad.ellipse((gw // 2 - 70, gh - 75, gw // 2 + 80, gh + 45), fill=ACCENTS[4] + (58,))
    ad.ellipse((gw - 95, gh - 75, gw + 35, gh + 35), fill=ACCENTS[3] + (42,))
    aura = aura.filter(ImageFilter.GaussianBlur(24)).resize((WIDTH, HEIGHT), Image.Resampling.BILINEAR)
    canvas.alpha_composite(aura)

    # Subtle micro dot-grid
    dots = Image.new('RGBA', (WIDTH, HEIGHT), (0, 0, 0, 0))
    dd = ImageDraw.Draw(dots)
    for y in range(24, HEIGHT, 48):
        for x in range(24, WIDTH, 48):
            dd.point((x, y), fill=(255, 255, 255, 22))
            dd.point((x + 1, y), fill=(255, 255, 255, 14))
    canvas.alpha_composite(dots)
    return canvas


def _glass_tile(canvas, box, accent, radius=28, fill=GLASS_FILL, border_alpha=56, smudge_mode='corner'):
    """Render a frosted Dark Glassmorphism bento tile with soft color smudge and specular rim."""
    x0, y0, x1, y1 = (int(v) for v in box)
    bw, bh = x1 - x0, y1 - y0
    if bw <= 6 or bh <= 6:
        return
    layer = Image.new('RGBA', (bw, bh), fill)

    # Fast low-res ambient color smudge inside the card
    sw, sh = max(10, bw // 7), max(10, bh // 7)
    wash = Image.new('RGBA', (sw, sh), (0, 0, 0, 0))
    wd = ImageDraw.Draw(wash)
    if smudge_mode == 'hero':
        # Diagonal editorial dual-tone aura
        wd.ellipse((-sw // 4, -sh // 3, sw * 2 // 3, sh * 2 // 3), fill=accent + (82,))
        wd.ellipse((sw // 3, sh // 3, sw + sw // 3, sh + sh // 3), fill=ACCENTS[4] + (58,))
        wd.ellipse((sw // 2, -sh // 4, sw + sw // 4, sh // 2), fill=ACCENTS[1] + (36,))
    else:
        wd.ellipse((-sw // 3, -sh // 3, sw // 2, sh + sh // 4), fill=accent + (56,))
    wash = wash.filter(ImageFilter.GaussianBlur(max(4, min(sw, sh) // 2.4)))
    layer.alpha_composite(wash.resize((bw, bh), Image.Resampling.BILINEAR))

    # Diagonal glass sheen
    sheen = Image.new('RGBA', (bw, bh), (0, 0, 0, 0))
    ImageDraw.Draw(sheen).polygon([(0, 0), (int(bw * 0.55), 0), (0, int(bh * 0.45))], fill=(255, 255, 255, 8))
    layer.alpha_composite(sheen)

    # Clip to rounded tile
    mask = _rounded_mask((bw, bh), radius)
    layer.putalpha(ImageChops.multiply(layer.getchannel('A'), mask))

    # Crisp glass border + top specular rim
    ld = ImageDraw.Draw(layer)
    edge = lerp_color((255, 255, 255), accent, 0.34)
    ld.rounded_rectangle((1, 1, bw - 2, bh - 2), radius=min(radius, bw // 2, bh // 2),
                         outline=edge + (border_alpha,), width=2)
    ld.line([(radius, 2), (bw - radius, 2)], fill=(255, 255, 255, 76), width=1)
    paste_over(canvas, layer, x0, y0)


def _pill(canvas, x, y, label, bg, fg=TEXT, size=16, pad_x=16, height=32, border=None, anchor='lm', dot=None):
    """Draw a sleek translucent pill badge with optional glowing indicator dot."""
    font = fonts.font(fonts.face(settings.B), size)
    dot_space = 18 if dot else 0
    tw = int(font.getlength(label))
    pw = tw + pad_x * 2 + dot_space
    if anchor == 'rm':
        x0, y0 = int(x - pw), int(y - height // 2)
    elif anchor == 'mm':
        x0, y0 = int(x - pw // 2), int(y - height // 2)
    else:
        x0, y0 = int(x), int(y - height // 2)
    layer = Image.new('RGBA', (pw, height), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    ld.rounded_rectangle((0, 0, pw - 1, height - 1), radius=height // 2, fill=bg)
    if border:
        ld.rounded_rectangle((0, 0, pw - 1, height - 1), radius=height // 2, outline=border, width=1)
    if dot:
        cy = height // 2
        ld.ellipse((pad_x - 2, cy - 4, pad_x + 6, cy + 4), fill=dot + (255,))
    paste_over(canvas, layer, x0, y0)
    draw.draw_text(canvas, (x0 + pad_x + dot_space, y0 + height // 2), label, size, fg, anchor='lm', style=settings.B)
    return pw


def _hero_story(canvas, box, story, single=False):
    """Render the lead story inside a spacious glass hero tile."""
    x0, y0, x1, y1 = (int(v) for v in box)
    bw = x1 - x0
    accent = ACCENTS[0]
    _glass_tile(canvas, box, accent, radius=32, border_alpha=92, smudge_mode='hero')

    # Subtle oversized ghost index "01" in bottom-right for editorial depth
    ghost = Image.new('RGBA', (340, 260), (0, 0, 0, 0))
    draw.draw_text(ghost, (320, 210), '01', 210, accent + (28,), anchor='rb', style=settings.B)
    paste_over(canvas, ghost, x1 - 355, y1 - 265)

    # Top badge + slim accent rule
    _pill(canvas, x0 + 44, y0 + 54, 'TOP STORY', accent + (46,), fg=TEXT,
          size=17, pad_x=18, height=36, border=accent + (170,), dot=accent)
    # Decorative signal bars next to badge (visual rhythm)
    sig_ov = Image.new('RGBA', (80, 40), (0, 0, 0, 0))
    sd = ImageDraw.Draw(sig_ov)
    for i, h_bar in enumerate((12, 22, 16, 28, 18)):
        rx = 66 - i * 11
        sd.rounded_rectangle((rx - 3, 20 - h_bar // 2, rx + 3, 20 + h_bar // 2),
                             radius=2, fill=accent + (90 + i * 28,))
    paste_over(canvas, sig_ov, x1 - 116, y0 + 34)

    headline, source, date = story
    inner_w = bw - 88

    # Adaptive font sizing so short headlines punch and long headlines stay clean
    hlen = len(headline or '')
    if single:
        fsize, line_h, max_lines = (76, 98, 5) if hlen < 95 else (62, 82, 6)
    else:
        if hlen < 65:
            fsize, line_h, max_lines = 68, 88, 5
        elif hlen < 110:
            fsize, line_h, max_lines = 58, 76, 6
        else:
            fsize, line_h, max_lines = 50, 66, 7

    lines = _wrap(headline, fsize, inner_w, max_lines)
    text_top = y0 + 132
    avail = (y1 - 118) - text_top
    block_h = len(lines) * line_h
    y = text_top + max(0, (avail - block_h) // 2) + line_h // 2
    for line in lines:
        draw.draw_text(canvas, (x0 + 44, y), line, fsize, TEXT, anchor='lm', style=settings.B)
        y += line_h

    # Bottom metadata bar (translucent divider via overlay)
    div_y = y1 - 92
    div_ov = Image.new('RGBA', (bw - 88, 2), (255, 255, 255, 38))
    paste_over(canvas, div_ov, x0 + 44, div_y)
    my = y1 - 48
    if source:
        sw = _pill(canvas, x0 + 44, my, _cut(source.upper(), 17, int(inner_w * 0.55), settings.B),
                   (255, 255, 255, 20), fg=TEXT, size=17, pad_x=18, height=38,
                   border=(255, 255, 255, 48))
    else:
        sw = 0
    if date:
        draw.draw_text(canvas, (x0 + 44 + (sw + 22 if sw else 0), my),
                       _cut(date.upper(), 18, 300), 18, MUTED, anchor='lm', style=settings.B)


def _secondary_story(canvas, box, story, index):
    """Render one secondary headline inside a compact frosted Bento tile."""
    x0, y0, x1, y1 = (int(v) for v in box)
    bw = x1 - x0
    accent = ACCENTS[index % len(ACCENTS)]
    _glass_tile(canvas, box, accent, radius=24, border_alpha=54, smudge_mode='corner')

    # Thin glowing vertical accent indicator on left edge
    d = ImageDraw.Draw(canvas, 'RGBA')
    d.rounded_rectangle((x0 + 16, y0 + 24, x0 + 22, y1 - 24), radius=3, fill=accent + (235,))

    # Index badge top-left
    idx_label = f'0{index + 1}'
    _pill(canvas, x0 + 38, y0 + 30, idx_label, accent + (40,), fg=accent,
          size=15, pad_x=12, height=26, border=accent + (120,))

    headline, source, date = story
    text_x = x0 + 38
    room = bw - 68

    # Meta pinned to top-right
    if date:
        draw.draw_text(canvas, (x1 - 28, y0 + 30), _cut(date.upper(), 14, 180),
                       14, MUTED, anchor='rm', style=settings.B)

    top_y = y0 + 56
    bottom_reserve = 40 if source else 16
    avail_h = (y1 - bottom_reserve) - top_y
    fsize = 26 if len(headline or '') < 78 else 23
    line_h = fsize + 7
    max_lines = max(2, min(3, avail_h // line_h))
    lines = _wrap(headline, fsize, room, max_lines)
    block_h = len(lines) * line_h
    start_y = top_y + max(0, (avail_h - block_h) // 2)
    for k, line in enumerate(lines):
        draw.draw_text(canvas, (text_x, start_y + k * line_h + line_h // 2), line, fsize,
                       TEXT, anchor='lm', style=settings.B)

    if source:
        draw.draw_text(canvas, (text_x, y1 - 22), _cut(source.upper(), 15, room, settings.B),
                       15, lerp_color(MUTED, accent, 0.45), anchor='lm', style=settings.B)


def render(topic, stories, today, path):
    """Draw the 16:9 Dark Glassmorphism Bento news briefing card to path.
    stories: list of (headline, source, date), newest first.
    """
    with fonts.DRAW_LOCK:
        items = list(stories or [])[:5]
        canvas = _backdrop()

        # ---- Top Header Glass Strip ----
        header_box = (PAD, 28, WIDTH - PAD, 114)
        _glass_tile(canvas, header_box, ACCENTS[0], radius=24, fill=(14, 18, 34, 168), border_alpha=50, smudge_mode='corner')
        badge_w = _pill(canvas, PAD + 26, 71, 'NEWS', ACCENTS[0] + (225,), fg=(255, 255, 255),
                        size=20, pad_x=20, height=40, dot=(255, 255, 255))

        # Date & count pills on the right
        date_text = (today or '').upper()
        right_cursor = WIDTH - PAD - 24
        if date_text:
            dw = _pill(canvas, right_cursor, 71, _cut(date_text, 16, 260, settings.B),
                       (255, 255, 255, 18), fg=TEXT, size=16, pad_x=18, height=36,
                       border=(255, 255, 255, 44), anchor='rm')
            right_cursor -= dw + 12
        cnt_label = f'{len(items)} STOR{"Y" if len(items) == 1 else "IES"}'
        cw = _pill(canvas, right_cursor, 71, cnt_label,
                   ACCENTS[1] + (32,), fg=ACCENTS[1], size=15, pad_x=16, height=36,
                   border=ACCENTS[1] + (110,), anchor='rm')
        right_cursor -= cw + 24

        topic_x = PAD + 26 + badge_w + 26
        topic_w = max(160, right_cursor - topic_x)
        draw.draw_text(canvas, (topic_x, 71), _cut((topic or 'HEADLINES').strip(), 42, topic_w, settings.B),
                       42, TEXT, anchor='lm', style=settings.B)

        # ---- Bento Story Grid ----
        grid_top, grid_bot = 138, 984
        gap = 22
        if not items:
            _glass_tile(canvas, (PAD, grid_top, WIDTH - PAD, grid_bot), ACCENTS[1], radius=32, smudge_mode='hero')
            draw.draw_text(canvas, (WIDTH // 2, (grid_top + grid_bot) // 2),
                           'NO HEADLINES FOUND', 44, MUTED, anchor='mm', style=settings.B)
        elif len(items) == 1:
            _hero_story(canvas, (PAD, grid_top, WIDTH - PAD, grid_bot), items[0], single=True)
        else:
            hero_right = PAD + 1068
            _hero_story(canvas, (PAD, grid_top, hero_right, grid_bot), items[0], single=False)

            rest = items[1:]
            sec_x0 = hero_right + gap
            sec_h = (grid_bot - grid_top - gap * (len(rest) - 1)) // len(rest)
            for idx, story in enumerate(rest, start=1):
                sy0 = grid_top + (idx - 1) * (sec_h + gap)
                sy1 = sy0 + sec_h if idx < len(rest) else grid_bot
                _secondary_story(canvas, (sec_x0, sy0, WIDTH - PAD, sy1), story, idx)

        # ---- Bottom Slim Footer Strip ----
        foot_top, foot_bot = 1006, HEIGHT - 28
        _glass_tile(canvas, (PAD, foot_top, WIDTH - PAD, foot_bot), ACCENTS[1], radius=18,
                    fill=(12, 16, 30, 152), border_alpha=38, smudge_mode='corner')
        draw.draw_text(canvas, (PAD + 24, (foot_top + foot_bot) // 2),
                       'BRIEFING  ·  LATEST VERIFIED HEADLINES', 15, MUTED, anchor='lm', style=settings.B)

        # Deduplicated source pills along right side of footer
        seen, sources = set(), []
        for _, src, _ in items:
            s_clean = (src or '').strip()
            if s_clean and s_clean.lower() not in seen:
                seen.add(s_clean.lower())
                sources.append(s_clean.upper())
        sx = WIDTH - PAD - 20
        for s_lbl in sources[:5][::-1]:
            if sx < WIDTH // 2 + 60:
                break
            pw = _pill(canvas, sx, (foot_top + foot_bot) // 2, _cut(s_lbl, 13, 180, settings.B),
                       (255, 255, 255, 16), fg=MUTED, size=13, pad_x=13, height=26,
                       border=(255, 255, 255, 34), anchor='rm')
            sx -= pw + 8

        return save_photo(canvas, path, quality=92)
