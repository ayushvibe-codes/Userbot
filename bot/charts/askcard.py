"""`.c ask`: 16:9 AI infographic, saved as JPEG and sent as a photo preview.

Workflow:
1. If given a question (or replying to a message with an AI prompt), first generate the full AI response,
   then summarize its core points cleanly into structured card data.
   When replying to an existing answer with no new question, parse and summarize it directly.
2. Properly download/extract any attached or replied image and embed it inside the hero media frame.
3. Render with a maximalist high-contrast cyberpunk UI tailored to the content layout:
   - `compare` : Dual-column VS battle matrix
   - `steps`   : Numbered neon vertical pipeline
   - `stats`   : Oversized hero telemetry readout + 2x2 metric deck
   - `bullets` : Modular chamfered intel cards
   - `explain` : Headline terminal + insight deck boxes
4. Always send as a standard compressed photo (`force_document=False`), never as a file/document.
"""
import asyncio
import html
import io
import logging
import math
import re
import shutil
import tempfile
import unicodedata
from dataclasses import dataclass, field

from PIL import Image, ImageDraw, ImageOps

from bot.ai import assistant, providers
from bot.charts import cyber, draw
from bot.commands.registry import Command
from bot.core import links, markup, settings, state, ui
from bot.core.quoted import selected_part
from bot.quotes import fonts
from bot.web import images

log = logging.getLogger(__name__)

W, H = 1280, 720                    # 16:9, the largest size Telegram shows a photo at
MARGIN, GAP = 44, 18
HERO_WAIT = 4   # seconds to wait for a picture after the text is ready
MAX_CHARS, MAX_ITEMS, MAX_FILE = 2200, 8, 15 * 2 ** 20
IMAGE_TYPES = ('image/jpeg', 'image/png', 'image/webp', 'image/bmp')

CYAN = (0, 255, 240)
MAGENTA = (255, 30, 148)
GOLD = (255, 214, 10)
LIME = (46, 255, 160)
VIOLET = (176, 92, 255)
TEXT = cyber.TEXT
MUTED = cyber.MUTED
DARK = cyber.DARK
ACCENTS = (CYAN, MAGENTA, GOLD, LIME, VIOLET)
LAYOUT_NAMES = {
    'compare': 'VS MATRIX',
    'steps': 'EXEC PIPELINE',
    'stats': 'TELEMETRY',
    'bullets': 'INTEL DECK',
    'explain': 'NEURAL BRIEF',
}

NUMBERED = re.compile(r'^(\d{1,2})[.)]\s+(.+)$')
BULLET = re.compile(r'^[-*•✦➜▸◆➤→✔✅●■]\s*(.+)$')
LABEL_COLON = re.compile(r'^(.{2,42}?):\s+(.+)$')
LABEL_DASH = re.compile(r'^(.{2,42}?)\s+[—–-]\s+(.+)$')
COMPARE = re.compile(r'\bvs\.?\b|\bversus\b|\bcompar|\bdifference between\b|\bbetter than\b', re.I)
HOWTO = re.compile(r'\bhow (?:to|do|does|can|should)\b|\bsteps?\b|\bguide\b|\btutorial\b|\binstall|\bset ?up\b|\brecipe\b', re.I)
FACT = re.compile(r'\bhow (?:many|much|long|far|tall|old|big)\b|\bprice\b|\bcost\b|\bpopulation\b|\bwhen\b|\byear\b'
                  r'|\bpercent|\brate\b|\bspeed\b|\bsize\b|\bdistance\b|\bscore\b|\btotal\b|\bnet worth\b|\bdate\b', re.I)
NUMBER = re.compile(r'[₹$€£¥]?\s?\d[\d,]*(?:\.\d+)?\s?(?:%|crore|lakh|million|billion|thousand|GB|TB|MB|km|kg|GHz|MP'
                    r'|hours?|days?|years?)?')
SOURCES = re.compile(r'^\W*(?:sources?|references?)\b', re.I)


# ================= reading & summarizing =================

@dataclass
class Brief:
    layout: str
    title: str
    lead: str = ''
    items: list = field(default_factory=list)     # (label, body) pairs
    stats: list = field(default_factory=list)     # (value, caption) pairs
    notes: list = field(default_factory=list)


def clean_lines(text):
    text = re.sub(r'\*\*|__|`|(?m:^\s*#+\s*)', '', (text or '')[:MAX_CHARS])
    text = re.sub(r'```[\s\S]*?```', lambda m: m.group(0).replace('```', ''), text)
    return [ln.strip() for ln in text.splitlines() if ln.strip()]


def is_question_header(line):
    return re.sub(r'^\W+', '', line).strip() in {'Question', ui.small('Question')}


def split_label(text):
    for pattern in (LABEL_COLON, LABEL_DASH):
        m = pattern.match(text)
        if m:
            return m[1].strip(), m[2].strip()
    return '', text


def sentences(text):
    return [s.strip() for s in re.split(r'(?<=[.!?।])\s+', text) if s.strip()]


def chunk(parts, limit=300):
    out, cur = [], ''
    for s in parts:
        if cur and len(cur) + len(s) + 1 > limit:
            out.append(cur)
            cur = s
        else:
            cur = f'{cur} {s}'.strip()
    if cur:
        out.append(cur)
    return out[:6]


def summarize_core_points(raw, max_items=6):
    """Trim verbose AI output down to crisp, high-signal points for the graphic card."""
    lines = [ln for ln in clean_lines(raw) if not SOURCES.match(ln)]
    out = []
    for ln in lines:
        if len(ln) > 220 and not NUMBERED.match(ln) and not BULLET.match(ln):
            first = sentences(ln)[0]
            out.append(first[:220])
        else:
            out.append(ln)
    return '\n'.join(out[:max_items + 4])


def build_brief(raw, typed=''):
    """Determine layout and extract structured data from an AI response or replied message."""
    lines = [ln for ln in clean_lines(raw) if not SOURCES.match(ln)]
    question = ''
    if len(lines) >= 2 and is_question_header(lines[0]):
        question, lines = lines[1], lines[2:]
    numbered, bullets, prose = [], [], []
    for ln in lines:
        n, b = NUMBERED.match(ln), BULLET.match(ln)
        if n:
            numbered.append(n[2])
        elif b:
            bullets.append(b[1])
        else:
            prose.append(ln.lstrip('> ').strip())
    items = [split_label(t) for t in (numbered or bullets)][:MAX_ITEMS]
    lead_text = ' '.join(prose[:2])
    body = lead_text or ' '.join(f'{label}: {text}' if label else text for label, text in items)
    sents = sentences(body) or [body or 'AI Brief']
    subject = typed or question or body
    title = (typed or question or sents[0])[:90]

    if len(items) >= 2 and all(label for label, _ in items) and COMPARE.search(subject):
        layout = 'compare'
    elif len(items) >= 2 and (numbered or HOWTO.search(subject)):
        layout = 'steps'
    elif len(items) < 2 and FACT.search(subject) and NUMBER.search(sents[0]):
        layout = 'stats'
    elif len(items) >= 2:
        layout = 'bullets'
    else:
        layout = 'explain'

    brief = Brief(layout, title, items=items)
    if layout in ('compare', 'steps', 'bullets'):
        brief.lead = lead_text[:280]
    elif layout == 'stats':
        hero, rest = sents[0], sents[1:]
        brief.stats = [(NUMBER.search(hero)[0].strip(), hero)]
        extra = []
        for s in rest:
            m = NUMBER.search(s)
            if m and len(extra) < 3:
                extra.append((m[0].strip(), s[:110]))
        used = {cap for _, cap in extra}
        brief.stats += extra
        brief.notes = chunk([s for s in rest if s not in used])
    else:
        all_sents = sentences(' '.join(prose)) or sents
        brief.lead, rest = all_sents[0][:280], all_sents[1:]
        brief.notes = chunk(rest)
    return brief


# ================= 16:9 infographic =================

ICONS = ('🚀', '💡', '⚡', '🎯', '🔑', '📌', '🧩', '🔥')
PERCENT = re.compile(r'(\d{1,3}(?:\.\d+)?)\s?%')


def measure(text, size, style=0):
    return sum(size * 1.2 + 3 if path == draw.EMOJI else fonts.font(path, size).getlength(piece)
               for piece, path in draw.text_runs(text, style))


def ellipsize(text, size, width, style=0):
    if measure(text, size, style) <= width:
        return text
    while text and measure(text + '…', size, style) > width:
        text = text[:-1]
    return text.rstrip() + '…'


def wrap(text, size, width, max_lines, style=0):
    out, line = [], ''
    for word in (text or '').split():
        trial = f'{line} {word}'.strip()
        if measure(trial, size, style) <= width:
            line = trial
            continue
        if line:
            out.append(line)
        line = ellipsize(word, size, width, style)
        if len(out) > max_lines:
            break
    if line:
        out.append(line)
    if len(out) > max_lines:
        out = out[:max_lines]
        out[-1] = ellipsize(out[-1] + ' …', size, width, style)
    return out


def fit_text(img, box, text, size, fill, style=0, center=False, min_size=16, middle=True):
    """Write text inside box, shrinking the font until all of it fits (cut with … only at the smallest size)."""
    x0, y0, x1, y1 = box
    if not text or x1 <= x0 or y1 <= y0:
        return
    while True:
        rows = max(1, int((y1 - y0) // (size * 1.32)))
        lines = wrap(text, size, x1 - x0, 99, style)
        if len(lines) <= rows or size <= min_size:
            break
        size -= 1
    lines = wrap(text, size, x1 - x0, rows, style)
    y = y0 + max(0, (y1 - y0 - len(lines) * size * 1.32) / 2) if middle else y0
    for line in lines:
        draw.draw_text(img, ((x0 + x1) / 2 if center else x0, y), line, size, fill,
                       anchor='ma' if center else 'la', style=style)
        y += size * 1.32


def panel(img, box, color, fill=cyber.PANEL_FILL):
    cyber.chamfer_panel(img, box, color, cut=16, fill=fill, width=2, blur=6)


def badge(img, cx, cy, r, color, icon, number):
    """A round icon: the point's emoji, or its number when no emoji font is installed."""
    d = ImageDraw.Draw(img)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(12, 16, 36, 255), outline=color + (255,), width=4)
    glyph = draw.emoji_glyph(icon, int(r * 1.15))
    if glyph is not None:
        img.paste(glyph, (int(cx - glyph.width / 2), int(cy - glyph.height / 2)), glyph)
    else:
        draw.draw_text(img, (cx, cy), str(number), int(r), color, anchor='mm', style=settings.B)


def split_icon(label, body, index):
    """(icon, label, body): a leading emoji from the point is its icon, otherwise one is picked."""
    for which, text in enumerate((label, body)):
        runs = draw.text_runs(text[:8])
        symbol = text[:1] and unicodedata.category(text[0]) == 'So'
        if symbol or runs and runs[0][1] == draw.EMOJI:
            icon = runs[0][0] if runs and runs[0][1] == draw.EMOJI else text[:2 if text[1:2] == '\ufe0f' else 1]
            rest = text[len(icon):].strip()
            return (icon, rest, body) if which == 0 else (icon, label, rest)
    return ICONS[index % len(ICONS)], label, body


def tile(img, box, index, label, body):
    """One point: icon on the left, bold label and text on the right."""
    x0, y0, x1, y1 = box
    color = ACCENTS[index % len(ACCENTS)]
    icon, label, body = split_icon(label, body, index)
    panel(img, box, color, cyber.PANEL_ALT if index % 2 else cyber.PANEL_FILL)
    r = int(min(36, (y1 - y0) / 3, (x1 - x0) / 9))
    badge(img, x0 + 18 + r, (y0 + y1) / 2, r, color, icon, index + 1)
    left = x0 + 36 + 2 * r
    width = x1 - 16 - left
    if label and y1 - y0 >= 96:
        size = 30
        while size > 18 and len(wrap(body, size, width, 99)) * size * 1.32 > y1 - y0 - 62:
            size -= 1
        block = 40 + min(len(wrap(body, size, width, 99)) * size * 1.32, y1 - y0 - 62)
        top = y0 + (y1 - y0 - block) / 2
        draw.draw_text(img, (left, top), ellipsize(label.upper(), 26, width, settings.B), 26, color, style=settings.B)
        fit_text(img, (left, top + 40, x1 - 16, y1 - 8), body, size, TEXT, middle=False)
    else:
        fit_text(img, (left, y0 + 8, x1 - 16, y1 - 8), f'{label}: {body}' if label else body, 28, TEXT)


def tile_grid(img, box, items):
    x0, y0, x1, y1 = box
    if not items:
        return
    cols = 1 if len(items) == 1 or (len(items) <= 3 and x1 - x0 < 1000) else 2
    if len(items) == 3 and x1 - x0 >= 1000:
        cols = 3
    rows = math.ceil(len(items) / cols)
    w, h = (x1 - x0 - GAP * (cols - 1)) / cols, (y1 - y0 - GAP * (rows - 1)) / rows
    for i, (label, body) in enumerate(items):
        cx, cy = x0 + (i % cols) * (w + GAP), y0 + (i // cols) * (h + GAP)
        right = x1 if i == len(items) - 1 else cx + w      # the last tile fills its row
        if cols == 3:
            column(img, (int(cx), int(cy), int(right), int(cy + h)), i, label, body)
        else:
            tile(img, (int(cx), int(cy), int(right), int(cy + h)), i, label, body)


def column(img, box, index, label, body, number=None):
    """One tall card: big icon on top, then label and text."""
    x0, y0, x1, y1 = box
    color = ACCENTS[index % len(ACCENTS)]
    icon, label, body = split_icon(label, body, index)
    panel(img, box, color, cyber.PANEL_ALT if index % 2 else cyber.PANEL_FILL)
    badge(img, (x0 + x1) / 2, y0 + 62, 42, color, icon, index + 1)
    top = y0 + 118
    if number:
        draw.draw_text(img, ((x0 + x1) / 2, top), f'STEP {number}', 18, color, anchor='ma', style=settings.B)
        top += 30
    if label:
        fit_text(img, (x0 + 14, top, x1 - 14, top + 62), label.upper(), 30, color, settings.B, center=True)
        top += 68
    fit_text(img, (x0 + 16, top, x1 - 16, y1 - 14), body, 32, TEXT, center=True)


def body_steps(img, box, b):
    x0, y0, x1, y1 = box
    items = b.items[:8]
    if len(items) > 4 or x1 - x0 < 1000 and len(items) > 3:
        return tile_grid(img, box, [(label or f'Step {i + 1}', text) for i, (label, text) in enumerate(items)])
    gap = 44
    w = (x1 - x0 - gap * (len(items) - 1)) / len(items)
    for i, (label, text) in enumerate(items):
        left = int(x0 + i * (w + gap))
        column(img, (left, y0, int(left + w), y1), i, label, text, number=i + 1)
        if i < len(items) - 1:
            ax, ay = left + w + 8, y0 + 62
            ImageDraw.Draw(img).polygon([(ax, ay - 16), (ax + 28, ay), (ax, ay + 16)], fill=GOLD + (255,))


def body_compare(img, box, b):
    x0, y0, x1, y1 = box
    if len(b.items) != 2:
        return tile_grid(img, box, b.items)
    w = (x1 - x0 - GAP) // 2
    for i, (label, text) in enumerate(b.items):
        left = x0 + i * (w + GAP)
        column(img, (left, y0, left + w, y1), i, label, text)
    cx, cy = x0 + w + GAP // 2, y0 + 62
    ImageDraw.Draw(img).ellipse((cx - 38, cy - 38, cx + 38, cy + 38), fill=GOLD + (255,))
    draw.draw_text(img, (cx, cy), 'VS', 32, DARK, anchor='mm', style=settings.B)


def body_stats(img, box, b):
    x0, y0, x1, y1 = box
    value, caption = b.stats[0]
    extras = [('', cap) for _, cap in b.stats[1:]] + [('', note) for note in b.notes]
    extras = extras[:3]
    right = x0 + int((x1 - x0) * (0.46 if extras else 1))
    panel(img, (x0, y0, right, y1), MAGENTA, cyber.PANEL_ALT)
    cx = (x0 + right) / 2
    pct = PERCENT.search(value)
    if pct and float(pct[1]) <= 100:       # a ring chart for a percentage
        r, cy = 108, y0 + 136
        d = ImageDraw.Draw(img)
        d.arc((cx - r, cy - r, cx + r, cy + r), 0, 360, fill=(40, 30, 70, 255), width=30)
        d.arc((cx - r, cy - r, cx + r, cy + r), -90, -90 + 3.6 * float(pct[1]), fill=CYAN + (255,), width=30)
        draw.draw_text(img, (cx, cy), value, 46, TEXT, anchor='mm', style=settings.B)
        top = cy + r + 22
    else:
        size = 130
        while size > 44 and measure(value, size, settings.B) > right - x0 - 48:
            size -= 6
        draw.draw_text(img, (cx, y0 + 126), value, size, CYAN, anchor='mm', style=settings.B)
        top = y0 + 220
    fit_text(img, (x0 + 26, top, right - 26, y1 - 16), caption, 34, TEXT, center=True)
    if extras:
        h = (y1 - y0 - GAP * (len(extras) - 1)) / len(extras)
        for i, (label, text) in enumerate(extras):
            top = y0 + i * (h + GAP)
            tile(img, (right + GAP, int(top), x1, int(top + h)), i + 1, label, text)


def body_bullets(img, box, b):
    tile_grid(img, box, b.items[:6])


def body_explain(img, box, b):
    notes = [('', note) for note in b.notes[:4]]
    if notes:
        return tile_grid(img, box, notes)
    x0, y0, x1, y1 = box
    panel(img, box, VIOLET, cyber.PANEL_ALT)
    badge(img, (x0 + x1) / 2, y0 + 90, 56, CYAN, '💡', 1)
    fit_text(img, (x0 + 40, y0 + 170, x1 - 40, y1 - 24), b.lead or b.title, 40, TEXT, settings.B, center=True)


BODIES = {
    'explain': body_explain,
    'bullets': body_bullets,
    'steps': body_steps,
    'compare': body_compare,
    'stats': body_stats,
}


def open_picture(data):
    if not data:
        return None
    try:
        with Image.open(io.BytesIO(data)) as img:
            img.draft('RGB', (W, H))      # decode big JPEGs at a reduced size: much less RAM
            pic = img.convert('RGB')
        pic.thumbnail((W, H), Image.Resampling.BILINEAR)
        return pic
    except Exception:
        log.warning('Attached/replied picture could not be decoded; rendering card without it', exc_info=True)
        return None


def paste_picture(img, box, pic):
    """The whole picture inside box, over a dimmed copy of itself so there are no empty bars."""
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    frame = Image.blend(ImageOps.fit(pic, (w, h), method=Image.Resampling.BILINEAR),
                        Image.new('RGB', (w, h), (6, 8, 22)), 0.72)
    inner = ImageOps.contain(pic, (w, h), method=Image.Resampling.LANCZOS)
    frame.paste(inner, ((w - inner.width) // 2, (h - inner.height) // 2))
    mask = Image.new('L', (w, h), 0)
    ImageDraw.Draw(mask).polygon(cyber.chamfer_points((0, 0, w - 1, h - 1), 22), fill=255)
    img.paste(frame, (x0, y0), mask)
    cyber.chamfer_panel(img, box, MAGENTA, cut=22, fill=(0, 0, 0, 0), width=3, blur=8)


def render(brief, data, path):
    """Draw the infographic (always 16:9) and save it as a JPEG."""
    pic = open_picture(data)
    with fonts.DRAW_LOCK:
        img = cyber.backdrop(W, H, 'ask', grid_step=44, scanlines=True)
        cyber.hud_frame(img, 'ask', inset=12, arm=44)

        tag = LAYOUT_NAMES[brief.layout]
        tag_w = measure(tag, 18, settings.B) + 32
        ImageDraw.Draw(img).rounded_rectangle((MARGIN, 34, MARGIN + tag_w, 66), radius=8, fill=MAGENTA + (255,))
        draw.draw_text(img, (MARGIN + tag_w / 2, 50), tag, 18, DARK, anchor='mm', style=settings.B)
        fit_text(img, (MARGIN, 74, W - MARGIN, 140), brief.title.upper(), 46, TEXT, settings.B, center=True,
                 min_size=24)

        top = 154
        lead = brief.lead if brief.layout in ('bullets', 'steps', 'compare') else ''
        if brief.layout == 'explain' and brief.notes:
            lead = brief.lead
        if lead:
            panel(img, (MARGIN, top, W - MARGIN, top + 84), CYAN, cyber.PANEL_ALT)
            badge(img, MARGIN + 44, top + 42, 28, GOLD, '💡', '!')
            fit_text(img, (MARGIN + 90, top + 8, W - MARGIN - 20, top + 78), lead, 30, TEXT)
            top += 84 + GAP

        left, bottom = MARGIN, H - 40
        if pic is not None:
            paste_picture(img, (MARGIN, top, MARGIN + 344, bottom), pic)
            left += 344 + GAP
        BODIES[brief.layout](img, (left, top, W - MARGIN, bottom), brief)
        cyber.save_photo(img, path, quality=90)
    return path


# ================= media & command workflow =================

def is_picture(msg):
    if msg is None or msg.gif:
        return False
    if msg.photo:
        return True
    if msg.document is not None:
        mime = (msg.document.mime_type or '').split(';', 1)[0].strip().lower()
        return mime in IMAGE_TYPES or mime.startswith('image/')
    return False


async def picture_bytes(msg):
    if not is_picture(msg) or (getattr(msg.file, 'size', 0) or 0) > MAX_FILE:
        return None
    try:
        return await state.client.download_media(msg, bytes)
    except Exception:
        log.warning('Could not download media for .c ask card', exc_info=True)
        return None


def _generate_and_summarize(question, context=''):
    """Generate a crisp structured AI answer suitable for both the card and its formatted caption."""
    system = (
        'You are a sharp technical writer creating content for an infographic card. '
        'FIRST LINE: one direct 1–2 sentence answer (plain text, no heading, no bullets). '
        'Then a blank line followed by 3 to 5 concise bullets ("- Label: short explanation") OR numbered steps ("1. Step: detail"). '
        'For comparisons, use exactly 2 bullets ("- Option A: key summary" and "- Option B: key summary"). '
        'Keep every point punchy and high-signal. No URLs, no sources, no Markdown bold/code fences.'
    )
    prompt = f'Question: {question}'
    if context:
        prompt += f'\n\nContext:\n{context[:2000]}'
    full = providers.ai_text(system, prompt, providers.all_keys(), settings.MODELS[::-1], 650, True)
    return summarize_core_points(full)


def _build_caption(title, content):
    """Build a compact formatted Telegram caption (<pre> direct answer + <blockquote expandable>) under 1024 chars."""
    head = ui.heading(f'❓ {html.escape(links.visible_text((title or "Visual Brief")[:90]), False)}')
    cap_room = max(140, 820 - ui.visible_length(head))
    cap_html = assistant.format_ask_message(head, content, max_chars=cap_room)
    if ui.visible_length(cap_html) > 1000:
        cap_html = assistant.format_ask_message(head, content, max_chars=380)
    return markup.parse(cap_html)


async def askcard_cmd(ev):
    """.c ask [question/title]: image-only visual brief card with .img fallback hero image and formatted caption."""
    rep = await ev.get_reply_message()
    part = selected_part(ev)
    typed = ui.arg_of(ev)
    replied_text = part[0] if part else (rep.raw_text if rep and rep.raw_text else '')

    if not typed and not replied_text.strip():
        return await ui.say(ev, ui.card('Usage', [
            '<code>.c ask Python vs Java</code> · AI card + formatted caption',
            'Reply to a message with <code>.c ask</code> or attach an image',
        ]), 10)

    source = ev.message if is_picture(ev.message) else (rep if is_picture(rep) else None)

    async def job():
        tmp = tempfile.mkdtemp()
        try:
            # Fetch user media AND generate text in parallel when possible
            media_task = asyncio.ensure_future(picture_bytes(source)) if source is not None else None
            if typed and providers.ai_ready():
                content_task = asyncio.ensure_future(asyncio.to_thread(_generate_and_summarize, typed, replied_text))
                title = typed
            elif replied_text.strip() and not part and providers.ai_ready() and not is_question_header(clean_lines(replied_text)[0] if clean_lines(replied_text) else ''):
                content_task = asyncio.ensure_future(asyncio.to_thread(_generate_and_summarize, 'Summarize the core points clearly.', replied_text))
                title = ''
            else:
                content_task = None
                content = summarize_core_points(replied_text)
                title = typed

            hero_task = None
            subject = images.guess_subject(typed)
            if source is None and subject:
                hero_task = asyncio.ensure_future(images.fetch_image_bytes(subject))

            data = await media_task if media_task else None
            if content_task:
                content = await content_task
            brief = build_brief(content, title)

            # If no attached/replied image, fetch a fitting hero image using the .img scraper
            subject = subject or images.guess_subject(brief.title)
            if data is None and subject:
                if hero_task is None:
                    hero_task = asyncio.ensure_future(images.fetch_image_bytes(subject))
                done, _ = await asyncio.wait({hero_task}, timeout=HERO_WAIT)
                data = hero_task.result() if done else None

            path = await asyncio.to_thread(render, brief, data, tmp + '/card.jpg')
            plain, entities = _build_caption(title or brief.title, content)
            await ev.delete()
            await state.client.send_file(ev.chat_id, path, caption=plain, formatting_entities=entities,
                                         reply_to=rep.id if rep else None, force_document=False)
        except Exception as e:
            log.error('Card failed', exc_info=True, extra={'task': '.c ask', 'title': 'Card error'})
            await ui.say(ev, ui.card('Card failed', [html.escape(str(e))]), 10)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    await ui.with_progress(ev, 'Drawing chart', job())


COMMANDS = [
    Command(('c ask',), askcard_cmd, '.c ask [question/title]', 'AI visual brief card (photo + caption)',
            'Activity and charts', guide='.c ask Python vs Java  ·  reply to an answer with .c ask'),
]
