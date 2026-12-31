"""The .search vs graphic: a 16:9 dark glassmorphism card, drawn with Pillow like the other charts.

Two sides get the duel layout, three or four get a score table. vsdraw.py holds the drawing effects.
"""
import asyncio
import json
import logging
import math
import re

from PIL import Image, ImageChops, ImageDraw, ImageOps

from bot.charts import vsdraw as kit
from bot.charts.panels import save_photo
from bot.quotes import fonts

log = logging.getLogger(__name__)

WIDTH, HEIGHT = 1280, 720               # the layout; drawn at kit.SCALE: a 1920x1080 picture
MAX_METRICS = 4                         # metrics on the two-sided card
PICTURE_SIZE = (900, 600)               # pictures are shrunk to this before they are used

LINE = re.compile(r'(?m)^\W*CHART:\s*(\{.*\})\W*$')

WHITE, DARK, BASE = (255, 255, 255), (12, 17, 28), (7, 11, 19)
RED, BLUE, GOLD = (255, 42, 95), (0, 168, 255), (250, 204, 21)
MUTED, SOFT, GOLD_TEXT = (148, 163, 184), (203, 213, 225), (253, 224, 71)
# per side: main colour, glow colour, bar gradient, percentage, advantage text, advantage border
SIDES = (
    {'main': (255, 59, 107), 'deep': RED, 'bar': (RED, (255, 107, 139)), 'pct': (255, 92, 132),
     'adv': (255, 133, 162), 'edge': (255, 59, 107)},
    {'main': (25, 181, 255), 'deep': BLUE, 'bar': ((0, 136, 255), (56, 189, 248)), 'pct': (56, 189, 248),
     'adv': (125, 211, 252), 'edge': (25, 181, 255)},
)


def parse_chart(answer, count):
    """(answer without the CHART line, data or None). data is {'aspects': [...], 'scores': [[per thing], ...]}."""
    found = LINE.search(answer)
    if not found:
        return answer, None
    rest = (answer[:found.start()] + answer[found.end():]).strip()
    try:
        data = json.loads(found[1])
        aspects = [str(a)[:30] for a in data['aspects']][:6]
        scores = [[max(0.0, min(10.0, float(v))) for v in row] for row in data['scores']][:len(aspects)]
    except (ValueError, KeyError, TypeError):
        return rest, None
    if not aspects or len(scores) != len(aspects) or any(len(row) != count for row in scores):
        return rest, None
    return rest, {'aspects': aspects, 'scores': scores}


def _overall(scores, i):
    """A side's score out of 100: the mean of its metric scores."""
    return round(10 * sum(row[i] for row in scores) / len(scores))


def _name_size(name, base=42, max_chars=13):
    return base if len(name) <= max_chars else max(24, int(base * max_chars / len(name)))


def duel_facts(names, aspects, scores):
    """Everything the two-sided card says, worked out from the scores."""
    aspects, scores = aspects[:MAX_METRICS], scores[:MAX_METRICS]
    overall = [_overall(scores, 0), _overall(scores, 1)]
    left = round(100 * overall[0] / sum(overall)) if sum(overall) else 50
    sides = []
    for i, name in enumerate(names):
        badge = 'TIED' if overall[0] == overall[1] else 'LEADING' if overall[i] > overall[1 - i] else '#2'
        metrics = [(a.upper()[:14 if n < 2 else 18], row[i]) for n, (a, row) in enumerate(zip(aspects, scores))]
        lead, best = max(((row[i] - row[1 - i], a) for a, row in zip(aspects, scores)), key=lambda pair: pair[0])
        sides.append({'name': name, 'overall': overall[i], 'percent': (left, 100 - left)[i], 'badge': badge,
                      'gauges': metrics[:2], 'bars': metrics[2:],
                      'advantage': f'{best.upper()[:24]} (+{lead:g})' if lead > 0 else 'NONE'})
    return sides


# ---------------------------------------------------------------- pictures

def _picture(path):
    """The picture, shrunk and flattened onto the card's dark colour, or None when it cannot be read."""
    if not path:
        return None
    try:
        with Image.open(path) as source:
            source.draft('RGB', PICTURE_SIZE)
            picture = ImageOps.exif_transpose(source).convert('RGBA')
        picture.thumbnail(PICTURE_SIZE)
        flat = Image.new('RGB', picture.size, (11, 16, 26))
        flat.paste(picture, mask=picture.getchannel('A'))
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        log.warning('Picture could not be read for the VS card', exc_info=True)
        return None
    return flat


def _cover(picture, size):
    return ImageOps.fit(picture, size, Image.Resampling.LANCZOS)


def _no_picture(layer, centre):
    """The faint "picture" icon shown when none was found."""
    icon = Image.new('L', (384, 384), 0)
    pen = ImageDraw.Draw(icon)
    unit = 384 / 24
    at = lambda *points: [v * unit for v in points]
    pen.rounded_rectangle(at(2.2, 2.2, 21.8, 21.8), 3.8 * unit, outline=255, width=round(1.6 * unit))
    pen.ellipse(at(6.2, 6.2, 10.8, 10.8), outline=255, width=round(1.6 * unit))
    pen.line(at(21, 15, 16, 10, 5, 21), fill=255, width=round(1.6 * unit), joint='curve')
    side = round(kit.px(64))
    origin = round(centre[0] - side / 2), round(centre[1] - side / 2)
    kit.put(layer, icon.resize((side, side), Image.Resampling.LANCZOS), origin, WHITE, 0.22)


def _media(canvas, picture, i):
    """One side's picture area: tinted, the picture at 45%, fading towards the bottom and the middle."""
    size = round(kit.px(601.6)), round(kit.px(365))
    colour = SIDES[i]['main']
    layer = kit.radial(size, (0.82 if i else 0.18, 0.25), [(0, colour, 0.24), (0.6, colour, 0.05), (1, colour, 0)])
    if picture is None:
        _no_picture(layer, (size[0] / 2 + kit.px(20 if i else -20), size[1] / 2 - kit.px(32.5)))
    else:
        photo = _cover(picture, size).convert('RGBA')
        photo.putalpha(round(255 * 0.45))
        layer.alpha_composite(photo)
    down = kit.linear(size, 180, [(0.35, WHITE, 0.95), (1, WHITE, 0)]).getchannel('A')
    across = kit.linear(size, 270 if i else 90, [(0.48, WHITE, 1), (0.98, WHITE, 0)]).getchannel('A')
    layer.putalpha(ImageChops.multiply(layer.getchannel('A'), ImageChops.multiply(down, across)))
    canvas.alpha_composite(layer, (round(kit.px(678.4)) if i else 0, 0))


# ---------------------------------------------------------------- the two-sided card

def _background(size):
    canvas = Image.new('RGBA', size, BASE + (255,))
    halves = (
        ((0, 0, 0.565, 0, 0.435, 1, 0, 1), (0.22, 0.40), RED, (120, 15, 48), 135, (22, 10, 20)),
        ((0.565, 0, 1, 0, 1, 1, 0.435, 1), (0.78, 0.40), BLUE, (10, 62, 128), 225, (9, 24, 41)),
    )
    for points, centre, bright, deep, angle, dark in halves:
        layer = kit.linear(size, angle, [(0, dark, 1), (0.65, BASE, 1)])
        layer.alpha_composite(kit.radial(size, centre, [(0, bright, 0.30), (0.48, deep, 0.14), (0.75, deep, 0)]))
        mask = Image.new('L', (size[0] * 2, size[1] * 2), 0)
        ImageDraw.Draw(mask).polygon([(points[n] * mask.width, points[n + 1] * mask.height)
                                      for n in range(0, 8, 2)], fill=255)
        canvas.paste(layer, (0, 0), mask.resize(size, Image.Resampling.BOX))
    return canvas


def _slash(canvas):
    """The glowing diagonal line, leaning 13 degrees."""
    lean = math.tan(math.radians(13))
    half_height, half_width = 446, 1.5 / math.cos(math.radians(13))
    ends = [(640 + lean * half_height, 360 - half_height), (640 - lean * half_height, 360 + half_height)]
    size = canvas.size
    mask = Image.new('L', (size[0] * 2, size[1] * 2), 0)
    corners = [(ends[0], -1), (ends[0], 1), (ends[1], 1), (ends[1], -1)]
    ImageDraw.Draw(mask).polygon([(kit.px(x + side * half_width) * 2, kit.px(y) * 2)
                                  for (x, y), side in corners], fill=255)
    mask = mask.resize(size, Image.Resampling.BOX)
    for colour, alpha, blur in (((255, 42, 95), 0.85, 28), ((25, 181, 255), 0.9, 16)):
        kit.put(canvas, kit.soft(mask, blur), (0, 0), colour, alpha)
    ramp = kit.linear((1, size[1]), 180, [(0, (25, 181, 255), 1), (0.5, (124, 92, 255), 1), (1, RED, 1)], cell=1)
    kit.put(canvas, mask, (0, 0), ramp.resize(size))


def _bar(canvas, box, colours, radius):
    mask, origin = kit.shape(box, radius)
    ramp = kit.linear((mask.width, 1), 90, [(0, colours[0], 1), (1, colours[1], 1)], cell=1)
    kit.put(canvas, mask, origin, ramp.resize(mask.size))


def _win_probability(canvas, sides):
    kit.write(canvas, (640, 22.5), 'WIN PROBABILITY', 11, WHITE, 0.65, spacing=1.8)
    for i, side in enumerate(sides):
        kit.write(canvas, (1064.7 if i else 215.3, 47), f'{side["percent"]}%', 21, SIDES[i]['pct'],
                  anchor='l' if i else 'r', shadow=(SIDES[i]['deep'], 0.65, 14, 0))
    track = (231.3, 40.5, 1048.8, 53.5)
    kit.glow(canvas, track, (0, 0, 0), 0.55, 18, radius=7, offset=(0, 4))
    kit.fill(canvas, track, WHITE, 0.08, radius=7)
    kit.border(canvas, track, 1, WHITE, 0.14, radius=7)
    start, end, gap = 234.3, 1045.8, 3
    split = start + (end - start - gap) * sides[0]['percent'] / 100
    for i, box in enumerate(((start, 43.5, split, 50.5), (split + gap, 43.5, end, 50.5))):
        if box[2] - box[0] < 1:
            continue
        kit.glow(canvas, box, SIDES[i]['deep'], 0.85, 14, radius=3.5)
        _bar(canvas, box, SIDES[i]['bar'], 3.5)
        inner = (box[2] - 3.5, 43.5, box[2], 50.5) if i == 0 else (box[0], 43.5, box[0] + 3.5, 50.5)
        if box[2] - box[0] > 7:   # the ends that meet in the middle are nearly square
            kit.fill(canvas, inner, SIDES[i]['bar'][1 - i], radius=2)


def _ovr(canvas, score, i):
    x = 1170 if i else 32
    box, colour = (x, 24, x + 78, 102), SIDES[i]['main']
    kit.glow(canvas, box, colour, 0.5, 20)
    kit.frost(canvas, box, 10)
    kit.fill(canvas, box, (11, 16, 26), 0.72)
    kit.inner_glow(canvas, box, colour, 0.25, 10)
    kit.border(canvas, box, 3.5, colour)
    kit.write(canvas, (x + 39, 55.5), str(score), 25, WHITE)
    kit.write(canvas, (x + 39, 76.5), 'OVR', 11, WHITE, 0.75, spacing=1)


def _vs_circle(canvas):
    centre = (640, 223.2)
    around = lambda r: (centre[0] - r, centre[1] - r, centre[0] + r, centre[1] + r)
    for i, shift in ((0, -10), (1, 10)):
        kit.glow(canvas, around(63), SIDES[i]['deep'], 0.55, 30, offset=(shift, 0))
    mask, origin = kit.shape(around(63))
    kit.put(canvas, mask, origin, kit.radial(mask.size, (0.5, 0.5), [(0, (24, 32, 50), 1), (1, (11, 15, 26), 1)]))
    outer, origin = kit.shape(around(66))
    inner, at = kit.shape(around(62.5))
    hole = Image.new('L', outer.size, 0)
    hole.paste(inner, (at[0] - origin[0], at[1] - origin[1]))
    ramp = kit.linear(outer.size, 125, [(0.35, RED, 1), (0.65, (25, 181, 255), 1)])
    kit.put(canvas, ImageChops.subtract(outer, hole), origin, ramp)
    kit.write(canvas, (640, 223.2), 'VS', 46, WHITE, spacing=2, gradient=(WHITE, (184, 199, 224)))


def _pill(canvas, centre, top, height, text, size, spacing, padding, look):
    """look is (fill, fill alpha, border, border alpha, text colour)."""
    width = kit.text_width(text, size, spacing) + 2 * padding + 3
    box = (centre - width / 2, top, centre + width / 2, top + height)
    colour, strength, edge, edge_strength, ink = look
    kit.fill(canvas, box, colour, strength, radius=height / 2)
    kit.border(canvas, box, 1.5, edge, edge_strength, radius=height / 2)
    kit.write(canvas, (centre, top + height / 2), text, size, ink, spacing=spacing)
    return box


def _title_block(canvas, side, i):
    centre = 979.2 if i else 300.8
    if side['badge'] == 'LEADING':
        width = kit.text_width('LEADING', 14, 1) + 39
        kit.glow(canvas, (centre - width / 2, 215, centre + width / 2, 243), GOLD, 0.25, 16, radius=14)
        look = (GOLD, 0.18, GOLD, 0.65, GOLD_TEXT)
    else:
        look = ((255, 59, 107), 0.18, (255, 59, 107), 0.55, (255, 122, 155))
    _pill(canvas, centre, 215, 28, side['badge'], 14, 1, 18, look)
    size = _name_size(side['name'])
    name = kit.fit(side['name'].upper(), size, 512, 1.5)
    kit.write(canvas, (centre, 277.5), name, size, WHITE, spacing=1.5, shadow=((0, 0, 0), 0.75, 22, 4))


def _gauge(canvas, cx, cy, label, score, i):
    around = lambda r: (cx - r, cy - r, cx + r, cy + r)
    colour = SIDES[i]['main']
    kit.glow(canvas, around(76), colour, 0.30, 26)
    ring, origin = kit.shape(around(76))
    done = Image.new('L', (ring.width * 4, ring.height * 4), 0)
    mx, my = (kit.px(cx) - origin[0]) * 4, (kit.px(cy) - origin[1]) * 4
    reach = kit.px(78) * 4
    if score > 0:
        ImageDraw.Draw(done).pieslice((mx - reach, my - reach, mx + reach, my + reach),
                                      -90, -90 + 36 * score, fill=255)
    done = done.resize(ring.size, Image.Resampling.BOX)
    kit.put(canvas, ImageChops.multiply(ring, ImageChops.invert(done)), origin, WHITE, 0.08)
    kit.put(canvas, ImageChops.multiply(ring, done), origin, colour)
    kit.fill(canvas, around(63), DARK)
    text = f'{label}:'
    size = min(13, 13 * 112 / max(1, kit.text_width(text, 13, 0.8)))
    kit.write(canvas, (cx, cy - 19), text, size, MUTED, spacing=0.8)
    kit.write(canvas, (cx, cy + 8.5), f'{score:g}/10', 31, WHITE)


def _stats(canvas, side, i):
    centre, left = (985.6, 742.4) if i else (294.4, 51.2)
    width, bars = 486.4, side['bars']
    drop = 0 if bars else 34   # without bars the gauges sit lower
    gauges = side['gauges']
    for n, (label, score) in enumerate(gauges):
        _gauge(canvas, centre + (n - (len(gauges) - 1) / 2) * 196, 494 + drop, label, score, i)
    each = (width - 26 * (len(bars) - 1)) / len(bars) if bars else 0
    for n, (label, score) in enumerate(bars):
        x = left + n * (each + 26)
        value = f'{score:g}/10'
        room = each - kit.text_width(value, 14) - 8
        kit.write(canvas, (x, 602), kit.fit(f'{label}:', 14, room), 14, SOFT, anchor='l')
        kit.write(canvas, (x + each, 602), value, 14, SOFT, anchor='r')
        track, origin = kit.shape((x, 618, x + each, 628), 5)
        kit.put(canvas, track, origin, WHITE, 0.1)
        if score > 0:
            _bar(canvas, (x, 618, x + each * score / 10, 628), SIDES[i]['bar'], 5)
    look = (SIDES[i]['deep'], 0.14, SIDES[i]['edge'], 0.5, SIDES[i]['adv'])
    text = f'ADVANTAGE: {side["advantage"]}'
    _pill(canvas, centre, 650, 36, kit.fit(text, 14, width - 56, 0.6), 14, 0.6, 26, look)


def _footer(canvas, y):
    kit.write(canvas, (640, y), 'AI ESTIMATE FROM WEB RESULTS', 10, WHITE, 0.45, spacing=1.6, bold=False)


def _duel(names, aspects, scores, pictures):
    sides = duel_facts(names, aspects, scores)
    canvas = _background((round(kit.px(WIDTH)), round(kit.px(HEIGHT))))
    for i in range(2):
        _media(canvas, pictures[i], i)
    _slash(canvas)
    _stats(canvas, sides[0], 0)
    _stats(canvas, sides[1], 1)
    for i, side in enumerate(sides):
        _title_block(canvas, side, i)
    _vs_circle(canvas)
    _win_probability(canvas, sides)
    for i, side in enumerate(sides):
        _ovr(canvas, side['overall'], i)
    _footer(canvas, 705.5)
    return canvas


# ---------------------------------------------------------------- three or four sides

def _wrap(text, size, width):
    """Lines no wider than `width`, breaking between words, or inside a word too long for a line."""
    lines = ['']
    for word in text.split():
        joined = f'{lines[-1]} {word}'.strip()
        if kit.text_width(joined, size) <= width:
            lines[-1] = joined
            continue
        if lines[-1]:
            lines.append('')
        for c in word:
            if lines[-1] and kit.text_width(lines[-1] + c, size) > width:
                lines.append('')
            lines[-1] += c
    return lines[:3]


def _multi(names, aspects, scores, pictures):
    size = round(kit.px(WIDTH)), round(kit.px(HEIGHT))
    canvas = Image.new('RGBA', size, BASE + (255,))
    for x, colour in ((0.85, BLUE), (0.15, RED)):
        canvas.alpha_composite(kit.radial(size, (x, 0.2), [(0, colour, 0.24), (0.55, colour, 0)]))
    overall = [_overall(scores, i) for i in range(len(names))]
    column = (1192 - 220 - 12 * len(names)) / len(names)
    lefts = [276 + i * (column + 12) for i in range(len(names))]
    tallest = 227 if any(pictures) else 57
    for i, (name, picture, x) in enumerate(zip(names, pictures, lefts)):
        middle = x + column / 2
        top = 36 + (tallest - (227 if picture else 57)) / 2
        if picture:
            mask, origin = kit.shape((x, top, x + column, top + 170), 18)
            kit.put(canvas, mask, origin, _cover(picture, mask.size))
            top += 170
        kit.write(canvas, (middle, top + 24), kit.fit(name.upper(), 24, column), 24, WHITE)
        ink = GOLD_TEXT if overall[i] == max(overall) else MUTED
        kit.write(canvas, (middle, top + 47.5), f'{overall[i]} OVR', 16, ink)
    y = 36 + tallest + 12
    for aspect, row in zip(aspects[:5], scores):
        lines = _wrap(aspect.upper(), 16, 220)
        for n, line in enumerate(lines):
            kit.write(canvas, (44, y + 29 + (n - (len(lines) - 1) / 2) * 19), line, 16, SOFT, anchor='l')
        for value, x in zip(row, lefts):
            box, best = (x, y, x + column, y + 58), value == max(row)
            kit.fill(canvas, box, GOLD if best else WHITE, 0.14 if best else 0.05, radius=14)
            if best:
                kit.border(canvas, box, 1.5, GOLD, 0.65, radius=14)
            kit.write(canvas, (x + column / 2, y + 29), f'{value:g}', 24, WHITE if best else MUTED)
        y += 70
    _footer(canvas, 700.5)
    return canvas


# ---------------------------------------------------------------- render

def draw_card(names, data, pictures, path):
    """Draw the card to `path` (JPEG) for 2 to 4 names and return the path. `pictures` holds a file path
    or None per name. Blocking."""
    loaded = [_picture(p) for p in pictures]
    build = _duel if len(names) == 2 else _multi
    with fonts.DRAW_LOCK:
        return save_photo(build(names, data['aspects'], data['scores'], loaded), path, quality=92)


async def render(names, data, pictures, path):
    """draw_card off the event loop."""
    return await asyncio.to_thread(draw_card, names, data, pictures, path)
