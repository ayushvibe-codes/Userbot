"""Chart shapes: 3D bars, donut, gauge, radar, score ring and spline."""
from PIL import Image, ImageDraw

from bot.charts.palette import MUTED, TEXT, lerp_color
from bot.charts.panels import _fast_blur, gradient_bar, paste_over


def extruded_bar_3d(img, box, c_start, c_end, depth=8, radius=6):
    """Horizontal 3D beveled bar: drop shadow, darker extruded underside, bright top bevel, neon gradient face."""
    x0, y0, x1, y1 = (int(v) for v in box)
    bw, bh = x1 - x0, y1 - y0
    if bw <= 3 or bh <= 3:
        return
    d = max(3, min(depth, bh // 2))
    side_c = lerp_color(c_start, (6, 8, 18), 0.56)
    side_end = lerp_color(c_end, (6, 8, 18), 0.56)
    top_hi = lerp_color(c_start, (255, 255, 255), 0.44)
    end_hi = lerp_color(c_end, (255, 255, 255), 0.52)

    layer = Image.new('RGBA', img.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    # Soft drop shadow
    ld.polygon(
        [(x0 + 3, y1 + 2), (x1 + d + 2, y1 + 2), (x1 + d + 2, y1 + d + 2), (x0 + d + 2, y1 + d + 2)],
        fill=(0, 0, 0, 88),
    )
    # Extruded bottom face
    ld.polygon(
        [(x0, y1), (x1, y1), (x1 + d, y1 - d // 2), (x0 + d, y1 - d // 2)],
        fill=side_c + (245,),
    )
    # Extruded right cap face
    ld.polygon(
        [(x1, y0), (x1 + d, y0 - d // 2), (x1 + d, y1 - d // 2), (x1, y1)],
        fill=side_end + (255,),
    )
    # Extruded top specular bevel
    ld.polygon(
        [(x0, y0), (x0 + d, y0 - d // 2), (x1 + d, y0 - d // 2), (x1, y0)],
        fill=top_hi + (240,),
    )
    img.alpha_composite(layer)

    # Front neon gradient face
    gradient_bar(img, (x0, y0, x1, y1), c_start, c_end, radius=min(radius, bh // 2, bw // 2), vertical=False)

    # Glossy top rim line + subtle right highlight edge
    dd = ImageDraw.Draw(img)
    dd.line([(x0 + 4, y0 + 2), (x1 - 4, y0 + 2)], fill=(255, 255, 255, 130), width=1)
    dd.line([(x1, y0), (x1 + d, y0 - d // 2)], fill=end_hi + (220,), width=1)


def extruded_column_3d(img, box, c_top, c_bot, depth_x=10, depth_y=8, highlight=False):
    """Vertical 3D isometric prism column with glowing diamond top face, right shaded face, and soft base shadow."""
    x0, y0, x1, y1 = (int(v) for v in box)
    bw, bh = x1 - x0, y1 - y0
    if bw <= 3 or bh <= 3:
        return
    dx = max(4, min(depth_x, max(4, bw // 2)))
    dy = max(4, min(depth_y, max(4, bw // 2)))
    right_c = lerp_color(c_bot, (5, 7, 16), 0.52)
    right_top = lerp_color(c_top, (8, 10, 22), 0.42)
    cap_c = lerp_color(c_top, (255, 255, 255), 0.36 if highlight else 0.25)

    # Base shadow + soft glow for peak column
    shadow = Image.new('RGBA', img.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.ellipse((x0 - 3, y1 - 4, x1 + dx + 4, y1 + 8), fill=(0, 0, 0, 105))
    if highlight:
        sd.rectangle((x0 - 6, y0 - dy - 4, x1 + dx + 6, y1 + 4), fill=c_top + (52,))
    img.alpha_composite(_fast_blur(shadow, 7) if highlight else shadow)

    # Right 3D extruded face (subtle vertical fade approximated in 2 polygons)
    side = Image.new('RGBA', img.size, (0, 0, 0, 0))
    sdd = ImageDraw.Draw(side)
    mid_y = (y0 + y1) // 2
    sdd.polygon([(x1, y0), (x1 + dx, y0 - dy), (x1 + dx, mid_y - dy), (x1, mid_y)], fill=right_top + (245,))
    sdd.polygon([(x1, mid_y), (x1 + dx, mid_y - dy), (x1 + dx, y1 - dy), (x1, y1)], fill=right_c + (245,))
    # Glowing isometric top cap
    sdd.polygon([(x0, y0), (x0 + dx, y0 - dy), (x1 + dx, y0 - dy), (x1, y0)], fill=cap_c + (255,))
    sdd.line([(x0, y0), (x0 + dx, y0 - dy), (x1 + dx, y0 - dy), (x1, y0), (x0, y0)],
             fill=(255, 255, 255, 190 if highlight else 120), width=1)
    img.alpha_composite(side)

    # Front gradient face
    gradient_bar(img, (x0, y0, x1, y1), c_top, c_bot, radius=2, vertical=True)
    dd = ImageDraw.Draw(img)
    dd.line([(x0 + 2, y0 + 1), (x0 + 2, y1 - 2)], fill=(255, 255, 255, 85), width=1)


def donut_3d(values, colors, width=420, height=340, depth=34, inner_ratio=0.52, tilt=0.68):
    """Render a tilted 3D extruded cylinder donut chart as a crisp RGBA image."""
    scale = 2
    sw, sh = width * scale, height * scale
    sd = depth * scale
    total = sum(v for v in values if v > 0) or 1
    out = Image.new('RGBA', (sw, sh), (0, 0, 0, 0))

    cx = sw / 2
    rx = sw * 0.43
    ry = rx * tilt
    cy_top = (sh - sd) / 2
    bbox_top = (cx - rx, cy_top - ry, cx + rx, cy_top + ry)
    irx, iry = rx * inner_ratio, ry * inner_ratio

    # Build slice definitions
    slices = []
    angle = -90.0
    for i, val in enumerate(values):
        if val <= 0:
            continue
        sweep = 360.0 * val / total
        slices.append((angle, angle + sweep - 1.4, colors[i % len(colors)]))
        angle += sweep

    # Extrude bottom -> top layers to build genuine 3D thickness
    layers = max(12, sd // 3)
    step = sd / layers
    for layer_i in range(layers, 0, -1):
        oy = layer_i * step
        shade = 0.42 + 0.24 * (1 - layer_i / layers)
        tmp = Image.new('RGBA', (sw, sh), (0, 0, 0, 0))
        td = ImageDraw.Draw(tmp)
        bb = (bbox_top[0], bbox_top[1] + oy, bbox_top[2], bbox_top[3] + oy)
        for a0, a1, col in slices:
            c_dark = lerp_color(col, (6, 8, 20), shade)
            td.pieslice(bb, a0, a1, fill=c_dark + (255,))
        td.ellipse((cx - irx, cy_top + oy - iry, cx + irx, cy_top + oy + iry), fill=(0, 0, 0, 0))
        out.alpha_composite(tmp)

    # Top glowing face
    top = Image.new('RGBA', (sw, sh), (0, 0, 0, 0))
    tdd = ImageDraw.Draw(top)
    for a0, a1, col in slices:
        tdd.pieslice(bbox_top, a0, a1, fill=col + (252,))
        tdd.arc(bbox_top, a0, a1, fill=lerp_color(col, (255, 255, 255), 0.45) + (240,), width=3 * scale)
    tdd.ellipse((cx - irx, cy_top - iry, cx + irx, cy_top + iry), fill=(0, 0, 0, 0))
    out.alpha_composite(top)

    return out.resize((width, height), Image.Resampling.LANCZOS)


def gauge_arc(img, center, radius, ratio, c_active, c_rest, c_accent=None, thickness=28):
    """Draw a semi-circular HUD engagement speedometer gauge with 3D rim shading and glowing pointer."""
    import math
    cx, cy = center
    scale = 2
    pad = thickness + 24
    size = (radius + pad) * 2
    layer = Image.new('RGBA', (size * scale, size * scale), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    lc = size * scale / 2
    r = radius * scale
    th = thickness * scale
    box = (lc - r, lc - r, lc + r, lc + r)

    # Base dark bevel arc
    ld.arc(box, 180, 360, fill=(22, 26, 48, 240), width=th + 4)
    # Inactive/silent segment
    split_deg = 180 + max(0.0, min(1.0, ratio)) * 180.0
    if split_deg < 359:
        ld.arc(box, split_deg + 1.2, 360, fill=c_rest + (225,), width=th)
    # Active segment
    if split_deg > 181:
        ld.arc(box, 180, split_deg - 1.2, fill=c_active + (248,), width=th)
        # Inner specular highlight rim
        hr = r - th * 0.25
        ld.arc((lc - hr, lc - hr, lc + hr, lc + hr), 180, split_deg - 1.2, fill=(255, 255, 255, 110), width=3)

    # Precision radial ticks around the outside
    tr_out = r + 14 * scale
    for deg in range(180, 361, 15):
        rad = math.radians(deg)
        tlen = (10 if deg % 45 == 0 else 5) * scale
        ld.line(
            [(lc + math.cos(rad) * (tr_out - tlen), lc + math.sin(rad) * (tr_out - tlen)),
             (lc + math.cos(rad) * tr_out, lc + math.sin(rad) * tr_out)],
            fill=(c_accent or c_active) + (195,), width=2 * scale,
        )

    # Glowing needle marker
    nrad = math.radians(split_deg)
    nx = lc + math.cos(nrad) * (r + 4 * scale)
    ny = lc + math.sin(nrad) * (r + 4 * scale)
    ld.ellipse((nx - 8 * scale, ny - 8 * scale, nx + 8 * scale, ny + 8 * scale),
               fill=(255, 255, 255, 255), outline=c_active + (255,), width=3 * scale)

    paste_over(img, layer.resize((size, size), Image.Resampling.LANCZOS), cx - size // 2, cy - size // 2)


def radar_poly(img, center, radius, labels, values, primary, secondary, text_color=TEXT, muted_color=MUTED, draw_text_fn=None):
    """Draw a glowing multi-axis radar/spider chart (values 0–100) for dossier & analytics cards."""
    import math
    cx, cy = center
    n = max(3, len(values))
    layer = Image.new('RGBA', img.size, (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)

    # Concentric grid polygons
    for ring in (0.25, 0.5, 0.75, 1.0):
        pts = []
        for i in range(n):
            ang = -math.pi / 2 + 2 * math.pi * i / n
            pts.append((cx + math.cos(ang) * radius * ring, cy + math.sin(ang) * radius * ring))
        ld.polygon(pts, outline=primary + (75 if ring < 1.0 else 155,), width=2 if ring == 1.0 else 1)

    # Spokes + data polygon
    data_pts = []
    for i, val in enumerate(values):
        ang = -math.pi / 2 + 2 * math.pi * i / n
        ox, oy = cx + math.cos(ang) * radius, cy + math.sin(ang) * radius
        ld.line([(cx, cy), (ox, oy)], fill=primary + (65,), width=1)
        frac = max(0.08, min(1.0, (val or 0) / 100.0))
        data_pts.append((cx + math.cos(ang) * radius * frac, cy + math.sin(ang) * radius * frac))

    ld.polygon(data_pts, fill=secondary + (72,), outline=primary + (245,), width=3)
    for px, py in data_pts:
        ld.ellipse((px - 6, py - 6, px + 6, py + 6), fill=primary + (255,), outline=(255, 255, 255, 230), width=2)
    img.alpha_composite(layer)

    if draw_text_fn is not None:
        for i, (lbl, val) in enumerate(zip(labels, values)):
            ang = -math.pi / 2 + 2 * math.pi * i / n
            lx = cx + math.cos(ang) * (radius + 26)
            ly = cy + math.sin(ang) * (radius + 22)
            anchor = 'mm'
            if math.cos(ang) > 0.35:
                anchor = 'lm'
            elif math.cos(ang) < -0.35:
                anchor = 'rm'
            draw_text_fn(img, (lx, ly), f'{lbl} {val}', 14, text_color if val >= 60 else muted_color, anchor=anchor, style=1)


def score_ring(img, center, radius, pct, primary, secondary, text_color=TEXT, muted_color=MUTED, draw_text_fn=None, label='SCORE'):
    """Glowing circular radial score ring gauge (0–100) with crisp inner readout."""
    import math
    cx, cy = center
    scale = 2
    th = 16
    size = (radius + th + 24) * 2
    layer = Image.new('RGBA', (size * scale, size * scale), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    lc = size * scale / 2
    r = radius * scale
    bb = (lc - r, lc - r, lc + r, lc + r)

    # Track
    ld.arc(bb, 0, 360, fill=(34, 40, 62, 220), width=th * scale)
    # Glowing progress sweep starting from top (-90 deg)
    clamped = max(0, min(100, pct))
    sweep = 360.0 * clamped / 100.0
    if sweep > 1:
        halo = Image.new('RGBA', layer.size, (0, 0, 0, 0))
        ImageDraw.Draw(halo).arc(bb, -90, -90 + sweep, fill=primary + (110,), width=(th + 10) * scale)
        layer.alpha_composite(_fast_blur(halo, 8))
        ld = ImageDraw.Draw(layer)
        # Segmented gradient feel (2 halves)
        half = min(sweep, sweep * 0.55)
        ld.arc(bb, -90, -90 + half, fill=secondary + (255,), width=th * scale)
        ld.arc(bb, -90 + half - 1, -90 + sweep, fill=primary + (255,), width=th * scale)
        # Rounded cap dot at start & end
        for deg, col in ((-90, secondary), (-90 + sweep, primary)):
            rad = math.radians(deg)
            dx, dy = lc + math.cos(rad) * r, lc + math.sin(rad) * r
            cr = th * scale / 2
            ld.ellipse((dx - cr, dy - cr, dx + cr, dy + cr), fill=col + (255,))

    paste_over(img, layer.resize((size, size), Image.Resampling.LANCZOS), cx - size // 2, cy - size // 2)
    if draw_text_fn is not None:
        draw_text_fn(img, (cx, cy - 8), f'{clamped}%', int(radius * 0.52), text_color, anchor='mm', style=1)
        draw_text_fn(img, (cx, cy + int(radius * 0.34)), label.upper(), 12, muted_color, anchor='mm', style=1)


def _catmull_rom(pts, steps=12):
    """Smooth Catmull-Rom spline interpolation through control points [(x, y), ...]."""
    if len(pts) < 3:
        return pts
    out = []
    padded = [pts[0]] + list(pts) + [pts[-1]]
    for i in range(1, len(padded) - 2):
        p0, p1, p2, p3 = padded[i - 1], padded[i], padded[i + 1], padded[i + 2]
        for s in range(steps):
            t = s / steps
            t2, t3 = t * t, t * t * t
            x = 0.5 * ((2 * p1[0]) + (-p0[0] + p2[0]) * t + (2 * p0[0] - 5 * p1[0] + 4 * p2[0] - p3[0]) * t2
                       + (-p0[0] + 3 * p1[0] - 3 * p2[0] + p3[0]) * t3)
            y = 0.5 * ((2 * p1[1]) + (-p0[1] + p2[1]) * t + (2 * p0[1] - 5 * p1[1] + 4 * p2[1] - p3[1]) * t2
                       + (-p0[1] + 3 * p1[1] - 3 * p2[1] + p3[1]) * t3)
            out.append((x, y))
    out.append(pts[-1])
    return out


def spline_area(img, box, values, primary, accent, text_color=TEXT, muted_color=MUTED, draw_text_fn=None):
    """Smooth glowing Catmull-Rom spline area chart with vertical gradient wash, AVG line pill, and peak callout."""
    x0, y0, x1, y1 = (int(v) for v in box)
    bw, bh = x1 - x0, y1 - y0
    if bw < 60 or bh < 60 or not values:
        return
    peak = max(values) if max(values) > 0 else 1
    peak_i = values.index(max(values))
    avg = sum(values) / max(1, len(values))

    # Y-axis horizontal gridlines
    d = ImageDraw.Draw(img)
    for step in range(4):
        gy = y0 + int(bh * step / 3)
        d.line([(x0, gy), (x1, gy)], fill=primary + (28,), width=1)
        if draw_text_fn is not None:
            val_lbl = str(round(peak * (3 - step) / 3))
            draw_text_fn(img, (x0 - 8, gy), val_lbl, 12, muted_color, anchor='rm')

    # Control points clamped inside plot box
    n = len(values)
    ctrl = []
    for i, val in enumerate(values):
        px = x0 + bw * (i / max(1, n - 1))
        py = y1 - (bh - 8) * (val / peak)
        ctrl.append((px, py))
    smooth = [(max(x0, min(x1, px)), max(y0, min(y1, py))) for px, py in _catmull_rom(ctrl, steps=10)]

    # Vertical gradient fill under curve
    mask = Image.new('L', (bw, bh), 0)
    local_pts = [(px - x0, py - y0) for px, py in smooth]
    ImageDraw.Draw(mask).polygon([(0, bh)] + local_pts + [(bw, bh)], fill=255)
    grad = Image.new('RGBA', (bw, bh), (0, 0, 0, 0))
    gd = ImageDraw.Draw(grad)
    for row in range(bh):
        a = int(115 * (1 - row / max(1, bh)) ** 1.35)
        gd.line([(0, row), (bw, row)], fill=primary + (a,))
    grad.putalpha(Image.composite(grad.split()[3], Image.new('L', (bw, bh), 0), mask))
    paste_over(img, grad, x0, y0)

    # Dashed average line + tiny AVG pill
    if avg > 0:
        avg_y = int(y1 - (bh - 8) * (avg / peak))
        for gx in range(x0, x1, 14):
            d.line([(gx, avg_y), (min(x1, gx + 7), avg_y)], fill=(255, 255, 255, 85), width=1)
        if draw_text_fn is not None:
            pw = 58
            px0 = x1 - pw - 6
            d.rounded_rectangle((px0, avg_y - 10, px0 + pw, avg_y + 10), radius=6,
                                fill=(14, 18, 32, 225), outline=primary + (110,), width=1)
            draw_text_fn(img, (px0 + pw / 2, avg_y), f'AVG {round(avg)}', 11, text_color, anchor='mm', style=1)

    # Soft glow behind spline stroke + crisp main line
    glow = Image.new('RGBA', img.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).line(smooth, fill=primary + (145,), width=7, joint='curve')
    img.alpha_composite(_fast_blur(glow, 5))
    ImageDraw.Draw(img).line(smooth, fill=lerp_color(primary, (255, 255, 255), 0.18) + (255,), width=4, joint='curve')

    # Glowing peak marker & callout bubble
    pkx, pky = ctrl[peak_i]
    d = ImageDraw.Draw(img)
    d.ellipse((pkx - 12, pky - 12, pkx + 12, pky + 12), fill=accent + (55,))
    d.ellipse((pkx - 6, pky - 6, pkx + 6, pky + 6), fill=accent + (255,), outline=(255, 255, 255, 240), width=2)
    if draw_text_fn is not None and max(values) > 0:
        bx = max(x0 + 26, min(x1 - 26, pkx))
        by = max(y0 - 20, pky - 28)
        d.rounded_rectangle((bx - 24, by - 13, bx + 24, by + 13), radius=10,
                            fill=accent + (46,), outline=accent + (235,), width=2)
        draw_text_fn(img, (bx, by), str(max(values)), 14, text_color, anchor='mm', style=1)
