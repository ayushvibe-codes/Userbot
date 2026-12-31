""".c ginfo: "The Hive", a group infographic where the membership is drawn as a honeycomb.

Each hexagon is one member (or an equal share of a big group), coloured by role."""
import math

from PIL import Image, ImageDraw

from bot.charts import activity, draw, panels
from bot.chat import groupstats
from bot.commands.registry import Command
from bot.core import ui

W, H = 1080, 1500
INK, MUTED, PANEL = (245, 244, 238), (146, 150, 170), (22, 24, 38)
ROLES = (('admins', 'ADMINS', (255, 196, 61)), ('bots', 'BOTS', (86, 204, 255)),
         ('members', 'MEMBERS', (112, 240, 164)), ('deleted', 'DELETED', (255, 92, 122)))
CELLS = 210                      # most hexagons drawn


def shares(values, cells):
    """Split `cells` in proportion to `values`. Every non-zero value keeps at least one cell."""
    total = sum(values)
    if total <= cells:
        return list(values)
    out = [max(1, int(v * cells / total)) if v else 0 for v in values]
    while sum(out) > cells:
        out[out.index(max(out))] -= 1
    while sum(out) < cells:
        out[max(range(len(out)), key=lambda i: values[i] * cells / total - out[i])] += 1
    return out


def hexagon(x, y, r):
    return [(x + r * math.cos(math.radians(60 * i - 90)), y + r * math.sin(math.radians(60 * i - 90)))
            for i in range(6)]


def honeycomb(d, colors, box):
    """Fill the box with one hexagon per colour, using the largest size that fits them all."""
    x0, y0, x1, y1 = box
    n = len(colors)
    for r in range(46, 7, -1):
        step_x, step_y = math.sqrt(3) * r, 1.5 * r
        per_row = int((x1 - x0 - step_x / 2) // step_x)
        rows = math.ceil(n / per_row)
        if (rows - 1) * step_y + 2 * r <= y1 - y0:
            break
    wide = min(n, per_row) * step_x
    top = y0 + (y1 - y0 - ((rows - 1) * step_y + 2 * r)) / 2 + r
    for i, color in enumerate(colors):
        row, col = divmod(i, per_row)
        x = (x0 + x1 - wide) / 2 + col * step_x + step_x / 4 + (step_x / 2 if row % 2 else 0) + step_x / 4
        d.polygon(hexagon(x, top + row * step_y, r - 3), fill=color)


def render(name, chat_id, stats, avatar, path):
    img = Image.new('RGB', (W, H), (10, 11, 20))
    d = ImageDraw.Draw(img, 'RGBA')
    for row in range(32):                                    # faint hive backdrop
        for col in range(20):
            d.polygon(hexagon(col * 62 + (31 if row % 2 else 0), row * 54, 34), outline=(255, 255, 255, 12))

    cx, cy, radius = W // 2, 230, 140
    d.polygon(hexagon(cx, cy, radius + 24), outline=ROLES[0][2], width=4)
    d.polygon(hexagon(cx, cy, radius + 10), outline=ROLES[1][2], width=2)
    size = radius * 2
    mask = Image.new('L', (size * 3, size * 3), 0)
    ImageDraw.Draw(mask).polygon(hexagon(size * 1.5, size * 1.5, size * 1.5), fill=255)
    mask = mask.resize((size, size), Image.LANCZOS)
    if avatar:
        face = draw.avatar_image(avatar, size, round_=False).convert('RGB')
    else:
        face = Image.new('RGB', (size, size), PANEL)
        draw.draw_text(face, (radius, radius), name[:1].upper(), 130, INK, anchor='mm')
    img.paste(face, (cx - radius, cy - radius), mask)

    draw.draw_text(img, (cx, 440), draw._fit(name, draw._font(54), W - 120), 54, INK, anchor='mm')
    draw.draw_text(img, (cx, 496), f'ID {chat_id}', 26, MUTED, anchor='mm')
    draw.draw_text(img, (cx, 590), f'{stats["total"]:,}', 110, INK, anchor='mm')
    draw.draw_text(img, (cx, 668), 'TOTAL IN THE HIVE', 24, MUTED, anchor='mm')

    values = [stats[key] for key, _, _ in ROLES]
    listed = sum(values) or 1
    for i, ((_, label, color), value) in enumerate(zip(ROLES, values)):
        x = 48 + i * 250
        d.rounded_rectangle((x, 710, x + 234, 880), radius=24, fill=PANEL)
        d.rounded_rectangle((x + 22, 710, x + 212, 716), radius=3, fill=color)
        draw.draw_text(img, (x + 117, 768), f'{value:,}', 56, color, anchor='mm')
        draw.draw_text(img, (x + 117, 818), label, 24, INK, anchor='mm')
        draw.draw_text(img, (x + 117, 854), f'{value * 100 / listed:.1f}%', 22, MUTED, anchor='mm')

    cells = shares(values, CELLS)
    colors = [color for (_, _, color), count in zip(ROLES, cells) for _ in range(count)]
    if colors:
        honeycomb(d, colors, (56, 920, W - 56, 1430))
    note = 'one hexagon = one account' if listed <= CELLS else f'one hexagon ≈ {listed / CELLS:.0f} accounts'
    if stats['listed'] < stats['total']:
        note += f' · based on {stats["listed"]:,} Telegram listed'
    draw.draw_text(img, (cx, 1464), note, 22, MUTED, anchor='mm')
    return panels.save_photo(img, path, quality=93)


async def cginfo_cmd(ev):
    """.c ginfo: the group's membership as an infographic."""
    if not await ui.group_only(ev):
        return

    async def job():
        chat = await ev.get_chat()
        name = ui.display_name(chat)
        stats = await groupstats.member_stats(ev.chat_id)
        avatar = await activity.avatar_bytes(chat)
        await activity.send_chart(ev, lambda path: render(name, ev.chat_id, stats, avatar, path), 'Group info')
    await ui.with_progress(ev, 'Drawing chart', job())


COMMANDS = [
    Command(('c ginfo',), cginfo_cmd, '.c ginfo', 'group infographic with member breakdown',
            'Activity and charts'),
]
