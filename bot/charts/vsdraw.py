"""Drawing kit for the VS card: the soft gradients, glows, frosted glass and spaced text Pillow lacks.

Every position and size is given on a 1280x720 layout and drawn at SCALE, so the picture is 1920x1080.
Shapes are drawn oversized and shrunk, which gives smooth edges. Only the area a shape or glow covers
is worked on, so memory stays small.
"""
import math

from PIL import Image, ImageChops, ImageDraw, ImageFilter

from bot.charts import draw
from bot.charts.panels import paste_over
from bot.core import settings
from bot.quotes import fonts

SCALE = 1.5
SMOOTH = 4       # shapes are drawn this many times larger, then shrunk
MEASURE = 200    # letter widths are read at this size: small sizes round them and text spreads out


def px(value):
    return value * SCALE


# ---------------------------------------------------------------- shapes

def shape(box, radius=None, pad=0):
    """(mask, (x, y)) of a rounded rectangle, or of an ellipse when radius is None. `pad` adds room around it."""
    x0, y0, x1, y1 = (px(v) for v in box)
    edge = math.ceil(px(pad))
    ox, oy = math.floor(x0) - edge, math.floor(y0) - edge
    size = math.ceil(x1) + edge - ox, math.ceil(y1) + edge - oy
    mask = Image.new('L', (size[0] * SMOOTH, size[1] * SMOOTH), 0)
    rect = [(x0 - ox) * SMOOTH, (y0 - oy) * SMOOTH, (x1 - ox) * SMOOTH - 1, (y1 - oy) * SMOOTH - 1]
    pen = ImageDraw.Draw(mask)
    if rect[2] > rect[0] and rect[3] > rect[1]:
        if radius is None:
            pen.ellipse(rect, fill=255)
        else:
            limit = min(rect[2] - rect[0], rect[3] - rect[1]) / 2
            pen.rounded_rectangle(rect, min(px(radius) * SMOOTH, limit), fill=255)
    return mask.resize(size, Image.Resampling.BOX), (ox, oy)


def faded(mask, alpha):
    return mask if alpha >= 1 else mask.point(lambda v: round(v * alpha))


def put(canvas, mask, origin, colour, alpha=1.0):
    """Paint through a mask. `colour` is an RGB tuple, or an image the size of the mask."""
    if isinstance(colour, Image.Image):
        layer = colour.convert('RGBA')
        layer.putalpha(ImageChops.multiply(layer.getchannel('A'), faded(mask, alpha)))
    else:
        layer = Image.new('RGBA', mask.size, colour + (0,))
        layer.putalpha(faded(mask, alpha))
    paste_over(canvas, layer, *origin)


def fill(canvas, box, colour, alpha=1.0, radius=None):
    put(canvas, *shape(box, radius), colour, alpha)


def border(canvas, box, width, colour, alpha=1.0, radius=None):
    outer, origin = shape(box, radius)
    x0, y0, x1, y1 = box
    inner, at = shape((x0 + width, y0 + width, x1 - width, y1 - width), None if radius is None else max(0, radius - width))
    hole = Image.new('L', outer.size, 0)
    hole.paste(inner, (at[0] - origin[0], at[1] - origin[1]))
    put(canvas, ImageChops.subtract(outer, hole), origin, colour, alpha)


def soft(mask, blur):
    """CSS blur length to Pillow: the standard deviation is half of it."""
    return mask.filter(ImageFilter.GaussianBlur(px(blur) / 2))


def glow(canvas, box, colour, alpha, blur, radius=None, offset=(0, 0)):
    """An outer box-shadow: a soft halo that stays outside the shape itself."""
    pad = blur * 1.6 + max(abs(offset[0]), abs(offset[1]))
    mask, origin = shape(box, radius, pad)
    moved = Image.new('L', mask.size, 0)
    moved.paste(mask, (round(px(offset[0])), round(px(offset[1]))))
    put(canvas, ImageChops.subtract(soft(moved, blur), mask), origin, colour, alpha)


def inner_glow(canvas, box, colour, alpha, blur):
    """An inset box-shadow on a circle."""
    mask, origin = shape(box, None, blur)
    halo = soft(ImageChops.invert(mask), blur)
    put(canvas, ImageChops.multiply(halo, mask), origin, colour, alpha)


def frost(canvas, box, blur, radius=None):
    """Blur what is already behind the shape (backdrop-filter)."""
    mask, (x, y) = shape(box, radius, blur)
    behind = canvas.crop((x, y, x + mask.width, y + mask.height))
    canvas.paste(behind.filter(ImageFilter.GaussianBlur(px(blur))), (x, y), mask)


# ---------------------------------------------------------------- gradients

def _mix(stops, t):
    """Colour (r, g, b, alpha 0-1) at position t of [(position, rgb, alpha)], mixed premultiplied as browsers do."""
    if t <= stops[0][0]:
        return (*stops[0][1], stops[0][2])
    for (p0, c0, a0), (p1, c1, a1) in zip(stops, stops[1:]):
        if t <= p1:
            f = (t - p0) / (p1 - p0) if p1 > p0 else 1
            a = a0 + (a1 - a0) * f
            if a <= 0:
                return (*c0, 0.0)
            return (*(round((u * a0 * (1 - f) + v * a1 * f) / a) for u, v in zip(c0, c1)), a)
    return (*stops[-1][1], stops[-1][2])


def _field(size, position, stops, cell):
    """A gradient computed on a small grid and enlarged. position(x, y) gives t for a point of the box."""
    width, height = size
    small = max(2, round(width / cell)), max(2, round(height / cell))
    data = bytearray()
    for j in range(small[1]):
        y = (j + 0.5) * height / small[1]
        for i in range(small[0]):
            r, g, b, a = _mix(stops, position((i + 0.5) * width / small[0], y))
            data += bytes((r, g, b, round(a * 255)))
    return Image.frombytes('RGBA', small, bytes(data)).resize(size, Image.Resampling.BILINEAR)


def linear(size, angle, stops, cell=4):
    """CSS linear-gradient(angle deg, stops) filling an image of `size` pixels."""
    width, height = size
    sin, cos = math.sin(math.radians(angle)), math.cos(math.radians(angle))
    length = abs(width * sin) + abs(height * cos)
    return _field(size, lambda x, y: ((x - width / 2) * sin - (y - height / 2) * cos) / length + 0.5, stops, cell)


def radial(size, centre, stops, cell=6):
    """CSS radial-gradient(circle at centre, stops): the circle reaches the farthest corner."""
    width, height = size
    cx, cy = centre[0] * width, centre[1] * height
    reach = math.hypot(max(cx, width - cx), max(cy, height - cy))
    return _field(size, lambda x, y: math.hypot(x - cx, y - cy) / reach, stops, cell)


# ---------------------------------------------------------------- text

def _parts(text, size, spacing, style=settings.B):
    """[(piece, font or None for emoji, advance in pixels)] with a font fallback per script."""
    parts, gap = [], px(spacing)
    for piece, path in draw.text_runs(text, style):
        if path == draw.EMOJI:
            glyph = draw.emoji_glyph(piece, round(px(size) * 1.1))
            if glyph is not None:
                parts.append((glyph, None, glyph.width + gap))
            continue
        font = fonts.font(path, px(size))
        # letters are spaced one by one; joined scripts (Arabic, Indic) must stay whole
        pieces = piece if spacing and all(ord(c) < 0x590 for c in piece) else [piece]
        ruler, ratio = fonts.font(path, MEASURE), px(size) / MEASURE
        parts += [(p, font, ruler.getlength(p) * ratio + gap * len(p)) for p in pieces]
    return parts


def text_width(text, size, spacing=0):
    return sum(part[2] for part in _parts(text, size, spacing)) / SCALE


def fit(text, size, width, spacing=0):
    if text_width(text, size, spacing) <= width:
        return text
    while text and text_width(text + '…', size, spacing) > width:
        text = text[:-1]
    return text + '…'


def write(canvas, xy, text, size, colour, alpha=1.0, spacing=0, anchor='m', shadow=None, gradient=None, bold=True):
    """Text (bold unless told otherwise) centred on xy[1]; anchor is 'l', 'm' or 'r'. shadow is (colour, alpha, blur, dy).
    gradient is (top colour, bottom colour) and replaces `colour`."""
    parts = _parts(text, size, spacing, settings.B if bold else 0)
    if not parts:
        return
    total = sum(part[2] for part in parts)
    pad = math.ceil(px(size + (shadow[2] * 1.6 + abs(shadow[3]) if shadow else 0)))
    x = px(xy[0]) - {'l': 0, 'm': total / 2, 'r': total}[anchor]
    ox, oy = math.floor(x) - pad, math.floor(px(xy[1] - size)) - pad
    layer = Image.new('RGBA', (math.ceil(total) + 2 * pad, math.ceil(px(2 * size)) + 2 * pad), colour + (0,))
    pen, at, middle = ImageDraw.Draw(layer), x - ox, px(xy[1]) - oy
    baseline = middle + px(size) * 0.35
    for piece, font, advance in parts:
        if font is None:
            layer.alpha_composite(piece, (round(at), max(0, round(middle - piece.height / 2))))
        else:
            pen.text((at, baseline), piece, font=font, fill=colour + (255,), anchor='ls')
        at += advance
    mask = layer.getchannel('A')
    if shadow:
        shade, strength, blur, dy = shadow
        moved = Image.new('L', layer.size, 0)
        moved.paste(mask, (0, round(px(dy))))
        put(canvas, soft(moved, blur), (ox, oy), shade, strength)
    if gradient:
        top, bottom = gradient
        ramp = linear((1, layer.height), 180, [(0.3, top, 1), (0.75, bottom, 1)], cell=1).resize(layer.size)
        put(canvas, mask, (ox, oy), ramp, alpha)
    else:
        layer.putalpha(faded(mask, alpha))
        paste_over(canvas, layer, ox, oy)
