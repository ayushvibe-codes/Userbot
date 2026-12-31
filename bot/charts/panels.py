"""Panels, glows, gradients and backdrops shared by the cards."""
import io

from PIL import Image, ImageDraw, ImageFilter

from bot.charts.palette import PANEL_FILL, THEMES, lerp_color


def chamfer_points(box, cut=18):
    """Octagonal chamfered rectangle polygon for high-contrast HUD panels."""
    x0, y0, x1, y1 = (int(v) for v in box)
    c = max(0, min(int(cut), (x1 - x0) // 4, (y1 - y0) // 4))
    return [
        (x0 + c, y0), (x1 - c, y0),
        (x1, y0 + c), (x1, y1 - c),
        (x1 - c, y1), (x0 + c, y1),
        (x0, y1 - c), (x0, y0 + c),
    ]


def paste_over(canvas, layer, x, y):
    """Alpha-composite layer onto canvas at (x, y), clipped safely to canvas bounds."""
    x, y = int(x), int(y)
    if x < 0:
        layer, x = layer.crop((-x, 0, layer.width, layer.height)), 0
    if y < 0:
        layer, y = layer.crop((0, -y, layer.width, layer.height)), 0
    w, h = min(layer.width, canvas.width - x), min(layer.height, canvas.height - y)
    if w > 0 and h > 0:
        canvas.alpha_composite(layer.crop((0, 0, w, h)), (x, y))


def _linear_gradient(width, height, c_start, c_end, vertical=True):
    """Fast gradient generator using a 1px strip resized smoothly — orders of magnitude faster than line loops."""
    if vertical:
        steps = max(2, min(height, 256))
        strip = Image.new('RGBA', (1, steps))
        px = strip.load()
        denom = steps - 1
        for i in range(steps):
            px[0, i] = lerp_color(c_start, c_end, i / denom) + (255,)
    else:
        steps = max(2, min(width, 256))
        strip = Image.new('RGBA', (steps, 1))
        px = strip.load()
        denom = steps - 1
        for i in range(steps):
            px[i, 0] = lerp_color(c_start, c_end, i / denom) + (255,)
    return strip.resize((max(1, width), max(1, height)), Image.Resampling.BILINEAR)


def _fast_blur(layer, radius):
    """Blur at half resolution and upscale smoothly — ~4x faster and 75% less RAM for soft neon glows."""
    if radius <= 2 or layer.width < 16 or layer.height < 16:
        return layer.filter(ImageFilter.GaussianBlur(radius))
    sw, sh = max(4, layer.width // 2), max(4, layer.height // 2)
    small = layer.resize((sw, sh), Image.Resampling.BILINEAR)
    blurred = small.filter(ImageFilter.GaussianBlur(max(1, radius / 2)))
    return blurred.resize(layer.size, Image.Resampling.BILINEAR)


def neon_rect(canvas, box, color, radius=14, width=3, blur=8, alpha=210):
    """Draw a glowing rounded rectangle halo + crisp border."""
    x0, y0, x1, y1 = (int(v) for v in box)
    if x1 <= x0 or y1 <= y0:
        return
    pad = blur * 2 + width * 2
    halo = Image.new('RGBA', (x1 - x0 + 2 * pad, y1 - y0 + 2 * pad), (0, 0, 0, 0))
    ImageDraw.Draw(halo).rounded_rectangle((pad, pad, x1 - x0 + pad, y1 - y0 + pad), radius,
                                           outline=color + (alpha,), width=width * 3)
    paste_over(canvas, _fast_blur(halo, blur), x0 - pad, y0 - pad)
    ImageDraw.Draw(canvas).rounded_rectangle((x0, y0, x1, y1), radius, outline=color + (255,), width=width)


def chamfer_panel(canvas, box, color, cut=16, fill=PANEL_FILL, width=2, blur=7, glow=True):
    """Draw a sharp chamfered panel with fast neon glow halo and subtle inner specular rim."""
    x0, y0, x1, y1 = (int(v) for v in box)
    if x1 <= x0 or y1 <= y0:
        return
    pts = chamfer_points((x0, y0, x1, y1), cut)
    if glow:
        pad = blur * 2 + width * 2
        local = [(px - x0 + pad, py - y0 + pad) for px, py in pts]
        halo = Image.new('RGBA', (x1 - x0 + 2 * pad, y1 - y0 + 2 * pad), (0, 0, 0, 0))
        ImageDraw.Draw(halo).polygon(local, outline=color + (175,), width=width * 3)
        paste_over(canvas, _fast_blur(halo, blur), x0 - pad, y0 - pad)
    layer = Image.new('RGBA', (x1 - x0 + 1, y1 - y0 + 1), (0, 0, 0, 0))
    local_pts = [(px - x0, py - y0) for px, py in pts]
    ld = ImageDraw.Draw(layer)
    ld.polygon(local_pts, fill=fill)
    if len(local_pts) >= 2:
        ld.line([(local_pts[0][0] + 2, local_pts[0][1] + 2), (local_pts[1][0] - 2, local_pts[1][1] + 2)],
                fill=(255, 255, 255, 38), width=2)
    ld.line(local_pts + [local_pts[0]], fill=color + (255,), width=width, joint='curve')
    paste_over(canvas, layer, x0, y0)


def backdrop(width, height, theme_name='active', grid_step=40, dot_mode=False, scanlines=True, palette=None):
    """Render a maximalist gradient canvas quickly with quarter-res ambient blooms, tactical grid, and scanlines."""
    theme = palette if palette is not None else THEMES.get(theme_name, THEMES['active'])
    bg_top, bg_bot = theme['bg_top'], theme['bg_bot']
    grid_c, sec_c = theme['grid'], theme['secondary']
    acc_c = theme.get('accent', sec_c)

    img = _linear_gradient(width, height, bg_top, bg_bot, vertical=True)

    # Ambient glow blooms rendered at 1/4 resolution for massive speed & RAM savings
    gw, gh = max(8, width // 4), max(8, height // 4)
    glow_small = Image.new('RGBA', (gw, gh), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow_small)
    r_tl = int(min(gw, gh) * 0.48)
    gd.ellipse((-r_tl // 2, -r_tl // 2, r_tl, r_tl), fill=grid_c + (44,))
    r_br = int(min(gw, gh) * 0.54)
    gd.ellipse((gw - r_br, gh - r_br, gw + r_br // 2, gh + r_br // 2), fill=sec_c + (40,))
    r_mid = int(min(gw, gh) * 0.34)
    gd.ellipse((gw - r_mid, gh // 4 - r_mid // 2, gw + r_mid // 3, gh // 4 + r_mid), fill=acc_c + (24,))
    glow_small = glow_small.filter(ImageFilter.GaussianBlur(max(4, min(gw, gh) // 8)))
    img.alpha_composite(glow_small.resize((width, height), Image.Resampling.BILINEAR))

    # Tactical grid or matrix dots
    overlay = Image.new('RGBA', (width, height), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    if dot_mode:
        for y in range(grid_step // 2, height, grid_step):
            for x in range(grid_step // 2, width, grid_step):
                od.rectangle((x - 1, y - 1, x + 1, y + 1), fill=grid_c + (42,))
    else:
        for x in range(0, width, grid_step):
            od.line([(x, 0), (x, height)], fill=grid_c + (22,))
        for y in range(0, height, grid_step):
            od.line([(0, y), (width, y)], fill=grid_c + (22,))

    for offset in range(-20, 120, 32):
        od.line([(width - 260 + offset, 0), (width + offset, 260)], fill=sec_c + (16,), width=2)

    if scanlines:
        for y in range(0, height, 4):
            od.line([(0, y), (width, y)], fill=(0, 0, 0, 32))

    img.alpha_composite(overlay)
    return img


def hud_frame(img, theme_name='active', inset=14, arm=48, ticks=True, palette=None):
    """Outer high-contrast HUD border with bright corner brackets and ruler tick marks."""
    theme = palette if palette is not None else THEMES.get(theme_name, THEMES['active'])
    p, s = theme['primary'], theme['secondary']
    w, h = img.size
    neon_rect(img, (inset, inset, w - inset, h - inset), p, radius=18, width=2, blur=6, alpha=165)
    d = ImageDraw.Draw(img)
    m = inset + 10
    r, b = w - m, h - m
    for x, y, dx, dy in ((m, m, 1, 1), (r, m, -1, 1), (m, b, 1, -1), (r, b, -1, -1)):
        d.line([(x, y), (x + dx * arm, y)], fill=s + (255,), width=4)
        d.line([(x, y), (x, y + dy * arm)], fill=s + (255,), width=4)
    if ticks:
        for x in range(m + arm + 24, w - m - arm - 24, 28):
            d.line([(x, inset - 4), (x, inset + 4)], fill=p + (150,), width=2)
            d.line([(x, h - inset - 4), (x, h - inset + 4)], fill=p + (150,), width=2)


def hazard_strip(img, x0, y0, x1, y1, color, step=16):
    """Diagonal warning stripe accent bar for high-contrast headers."""
    w, h = max(1, int(x1 - x0)), max(1, int(y1 - y0))
    strip = Image.new('RGBA', (w, h), (0, 0, 0, 0))
    sd = ImageDraw.Draw(strip)
    for x in range(-h, w + h, step):
        sd.polygon([(x, h), (x + step // 2, h), (x + step // 2 + h, 0), (x + h, 0)], fill=color + (215,))
    paste_over(img, strip, x0, y0)


def gradient_bar(img, box, c_start, c_end, radius=7, vertical=False):
    """Draw a smooth gradient bar inside `box` using fast resized strip."""
    x0, y0, x1, y1 = (int(v) for v in box)
    bw, bh = x1 - x0, y1 - y0
    if bw <= 1 or bh <= 1:
        return
    bar = _linear_gradient(bw, bh, c_start, c_end, vertical=vertical)
    mask = Image.new('L', (bw, bh), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, bw - 1, bh - 1), radius=min(radius, bw // 2, bh // 2), fill=255)
    bar.putalpha(mask)
    paste_over(img, bar, x0, y0)


def sparkline_bars(img, box, values, c_low, c_high, highlight_idx=None):
    """Draw a compact 24-bar neon rhythm sparkline inside `box`."""
    x0, y0, x1, y1 = (int(v) for v in box)
    n = max(1, len(values))
    peak = max(values) if values and max(values) > 0 else 1
    slot = (x1 - x0) / n
    bw = max(4, int(slot * 0.66))
    d = ImageDraw.Draw(img)
    for i, val in enumerate(values):
        cx = x0 + i * slot + slot / 2
        ratio = val / peak if val else 0
        bh = max(5, int((y1 - y0) * ratio))
        color = c_high if i == highlight_idx else lerp_color(c_low, c_high, ratio)
        bx0, bx1 = int(cx - bw / 2), int(cx + bw / 2)
        d.rounded_rectangle((bx0, y1 - bh, bx1, y1), radius=min(4, bw // 2),
                            fill=color + (255 if i == highlight_idx else 210,))


def save_photo(img, path, quality=90):
    """Save an RGBA/RGB Pillow image as a fast optimized JPEG for Telegram send_photo."""
    rgb = img.convert('RGB')
    rgb.save(path, 'JPEG', quality=quality, optimize=False)
    return path


def glass_panel(img, box, border_color, radius=22, fill=(14, 17, 30, 224), border_alpha=125, width=2, top_glow=False):
    """Clean rounded dark glass card with subtle specular top edge and optional ambient inner top wash."""
    x0, y0, x1, y1 = (int(v) for v in box)
    bw, bh = x1 - x0, y1 - y0
    if bw <= 4 or bh <= 4:
        return
    layer = Image.new('RGBA', (bw, bh), (0, 0, 0, 0))
    mask = Image.new('L', (bw, bh), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, bw - 1, bh - 1), radius=radius, fill=255)
    body = Image.new('RGBA', (bw, bh), fill)
    if top_glow:
        glow = Image.new('RGBA', (bw, bh), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        for row in range(min(bh, 130)):
            a = int(34 * (1 - row / max(1, min(bh, 130))) ** 1.6)
            gd.line([(0, row), (bw, row)], fill=border_color + (a,))
        body.alpha_composite(glow)
    body.putalpha(Image.composite(body.split()[3], Image.new('L', (bw, bh), 0), mask))
    layer.alpha_composite(body)
    ld = ImageDraw.Draw(layer)
    ld.rounded_rectangle((1, 1, bw - 2, bh - 2), radius=radius, outline=border_color + (border_alpha,), width=width)
    # Crisp subtle top specular edge
    ld.line([(radius, 2), (bw - radius, 2)], fill=(255, 255, 255, 42), width=1)
    paste_over(img, layer, x0, y0)


def tinted_backdrop(width, height, avatar_raw, palette):
    """Modern dark rounded-card backdrop with subtle blurred avatar-photo aura across the top header."""
    bg_top, bg_bot = palette['bg_top'], palette['bg_bot']
    p, s = palette['primary'], palette['secondary']
    base = _linear_gradient(width, height, bg_top, bg_bot, vertical=True)

    # Soft blurred avatar ambient glow in the header zone (if avatar exists)
    if avatar_raw:
        try:
            av = Image.open(io.BytesIO(avatar_raw)).convert('RGB')
            strip_h = int(height * 0.42)
            av_bg = av.resize((max(12, width // 8), max(12, strip_h // 8)), Image.Resampling.BILINEAR)
            av_bg = av_bg.filter(ImageFilter.GaussianBlur(8)).resize((width, strip_h), Image.Resampling.BILINEAR).convert('RGBA')
            # Fade smoothly downward into the dark canvas
            alpha_mask = Image.new('L', (width, strip_h), 0)
            ad = ImageDraw.Draw(alpha_mask)
            for y in range(strip_h):
                t = 1.0 - (y / max(1, strip_h))
                ad.line([(0, y), (width, y)], fill=int(110 * (t ** 1.7)))
            av_bg.putalpha(alpha_mask)
            base.alpha_composite(av_bg, (0, 0))
        except Exception:
            pass

    # Subtle ambient corner blooms
    gw, gh = max(8, width // 4), max(8, height // 4)
    bloom = Image.new('RGBA', (gw, gh), (0, 0, 0, 0))
    bd = ImageDraw.Draw(bloom)
    bd.ellipse((-gw // 4, -gh // 4, gw // 2, gh // 2), fill=p + (38,))
    bd.ellipse((gw // 2, gh // 2, gw + gw // 4, gh + gh // 4), fill=s + (30,))
    bloom = bloom.filter(ImageFilter.GaussianBlur(max(6, min(gw, gh) // 7)))
    base.alpha_composite(bloom.resize((width, height), Image.Resampling.BILINEAR))

    # Ultra-clean dark outer glass frame
    glass_panel(base, (18, 18, width - 18, height - 18), p, radius=30,
                fill=(10, 12, 22, 168), border_alpha=95, width=2, top_glow=False)
    # Subtle top accent bar
    bar_w = int(width * 0.44)
    bx0 = (width - bar_w) // 2
    gradient_bar(base, (bx0, 16, bx0 + bar_w, 21), p, s, radius=3)
    return base
