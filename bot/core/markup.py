"""Telegram HTML with spoilers, and the sources line.

Telethon's HTML parser has no spoiler tag, so <sp>text</sp> and <tg-spoiler>text</tg-spoiler> are marked here and
turned into real MessageEntitySpoiler entities. Everything else is parsed by Telethon as before. sources() builds
the line that names where a message's facts came from: clickable anchor text inside an italic spoiler, with zero
exposed raw URLs.
"""
import html
import re

from telethon import types
from telethon.extensions import html as tl_html

from bot.core import links

SP = re.compile(r'<(?:sp|tg-spoiler)>(.*?)</(?:sp|tg-spoiler)>', re.S | re.I)
BQ_EXP = re.compile(r'<blockquote\s+(?:expandable|collapsed)(?:\s*=\s*["\']?(?:true|1|yes)["\']?)?\s*>(.*?)</blockquote>', re.S | re.I)
OPEN, CLOSE = '\ue000', '\ue001'       # spoiler private-use sentinels
BQ_OPEN, BQ_CLOSE = '\ue002', '\ue003' # expandable blockquote private-use sentinels


def _extract_spans(plain, open_ch, close_ch):
    """Remove paired sentinel characters from plain text and return (new_plain, new_pos_map, spans)."""
    out, new_pos, new, opened, spans = [], [], 0, [], []
    for ch in plain:
        units = 2 if ord(ch) > 0xFFFF else 1
        new_pos.extend([new] * units)
        if ch == open_ch:
            opened.append(new)
        elif ch == close_ch:
            if opened:
                spans.append((opened.pop(), new))
        else:
            out.append(ch)
            new += units
    new_pos.append(new)
    return ''.join(out), new_pos, [s for s in spans if s[1] > s[0]]


def _remap_entities(entities, new_pos):
    remapped = []
    for e in entities:
        start = new_pos[e.offset]
        end = new_pos[min(len(new_pos) - 1, e.offset + e.length)]
        length = end - start
        if length > 0:
            e.offset = start
            e.length = length
            remapped.append(e)
    return remapped


def parse(text):
    """(plain text, entities) for Telegram, from our HTML.
    Handles <sp>/<tg-spoiler> as MessageEntitySpoiler and <blockquote expandable> as collapsed MessageEntityBlockquote."""
    marked = BQ_EXP.sub(lambda m: BQ_OPEN + m.group(1) + BQ_CLOSE, text or '')
    marked = SP.sub(lambda m: OPEN + m.group(1) + CLOSE, marked)
    plain, entities = tl_html.parse(marked)
    extra = []
    if OPEN in plain or CLOSE in plain:
        plain, pos_map, spans = _extract_spans(plain, OPEN, CLOSE)
        entities = _remap_entities(entities, pos_map)
        extra.extend(types.MessageEntitySpoiler(offset=s, length=end - s) for s, end in spans)
    if BQ_OPEN in plain or BQ_CLOSE in plain:
        # Also remap previously collected spoiler spans against the removed blockquote sentinels
        plain, pos_map, bq_spans = _extract_spans(plain, BQ_OPEN, BQ_CLOSE)
        entities = _remap_entities(entities, pos_map)
        extra = _remap_entities(extra, pos_map)
        try:
            extra.extend(types.MessageEntityBlockquote(offset=s, length=end - s, collapsed=True) for s, end in bq_spans)
        except TypeError:
            extra.extend(types.MessageEntityBlockquote(offset=s, length=end - s) for s, end in bq_spans)
    if extra:
        entities = sorted(entities + extra, key=lambda e: (e.offset, -e.length))
    return plain, entities


def _safe_label(label, url=None):
    cleaned = links.visible_text((label or '').strip())
    if (not cleaned or cleaned.lower().startswith(('http://', 'https://', 'www.'))) and url:
        cleaned = links.source_name(url)
    cleaned = re.sub(r'(?i)\b(?:https?://|www\.)\S+', '', cleaned).strip()
    # If the label itself still looks like a bare domain (e.g. wallpaperalchemy.com or site.org), strip its TLD
    if cleaned and re.fullmatch(r'[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+', cleaned):
        cleaned = links.source_name(cleaned)
    return cleaned or (links.source_name(url) if url else 'Source')


def sources(items, lead='Sources: '):
    """The sources line: items are (label, url) pairs, url may be None. Empty when there is nothing to name.
    Formatted as clickable anchor text inside italic spoilers (<i><tg-spoiler>...</tg-spoiler></i>) with zero
    exposed raw URLs or domain extensions."""
    parts = []
    seen = set()
    for label, url in items:
        if not label and not url:
            continue
        label = _safe_label(label, url)
        if not label or label.lower() in seen:
            continue
        seen.add(label.lower())
        if url and str(url).lower().startswith(('http://', 'https://')):
            parts.append(f'<a href="{html.escape(url)}">{html.escape(label, False)}</a>')
        else:
            parts.append(html.escape(label, False))
    if not parts:
        return ''
    return f'\n<blockquote><i><tg-spoiler>{lead}{" · ".join(parts)}</tg-spoiler></i></blockquote>'
