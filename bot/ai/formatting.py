"""Turns AI answers into Telegram messages."""
import re

from bot.core import links, markup, state, ui

SPOILER_MARK = re.compile(r'\|\|(.+?)\|\|', re.S)


SPOILER_SPAN = re.compile(markup.OPEN + '(.+?)' + markup.CLOSE, re.S)


_BULLET_LINE = re.compile(r'^(?:[-*•✦➜▸◆➤→])\s+(.*)$')


_TABLE_SEP = re.compile(r'^\|?(?:\s*:?-+:?\s*\|)+\s*:?-+:?\s*\|?$')


_MD_HEADING = re.compile(r'^\s*#{1,6}\s*')


def _escape_and_bold(line):
    """Convert a line containing **bold** or *emphasis* into Telegram HTML bold with zero raw **, * or #."""
    cleaned = _MD_HEADING.sub('', (line or '').strip())
    cleaned = re.sub(r'^[-*]\s+', '• ', cleaned)
    cleaned = cleaned.replace('`', '').replace('__', '')
    return links.render(cleaned).replace('**', '')


def _strip_ascii_table_line(ln):
    """Convert markdown/ASCII table rows (| a | b |) into clean mobile-friendly ✦ bullet lines;
    drop separator rows (|---|---|)."""
    stripped = ln.strip()
    if _TABLE_SEP.match(stripped):
        return None
    if stripped.startswith('|') and stripped.endswith('|') and stripped.count('|') >= 2:
        cells = [c.strip() for c in stripped.strip('|').split('|') if c.strip()]
        if not cells:
            return None
        if len(cells) >= 2:
            return f'✦ {cells[0]} — ' + ' · '.join(cells[1:])
        return f'✦ {cells[0]}'
    return ln


_DIRECT_PREFIX = re.compile(r'^(?:answer|direct\s*answer|tl;?dr|short\s*answer)\s*:\s*', re.I)


def split_direct_and_body(text, max_direct=160):
    """Split an AI response into (direct_answer_1_2_lines, explanation_markdown).
    Prefers an explicit first short line/paragraph or 'ANSWER:' line; falls back to the first sentence."""
    raw = (text or '').strip()
    raw = re.sub(r'(?im)^(?:\W*(?:sources?|references?)\s*:.*)$', '', raw).strip()
    if not raw:
        return 'No answer returned.', ''
    # Grab lines before the first ## heading or code fence
    lines = raw.splitlines()
    first_nonempty = next((i for i, l in enumerate(lines) if l.strip()), 0)
    head_line = lines[first_nonempty].strip()
    # If the model starts with a heading, extract the first sentence under it as the direct answer
    if _MD_HEADING.match(head_line) and head_line.startswith('#'):
        plain_all = _MD_HEADING.sub('', head_line).replace('**', '').strip()
        rest_lines = lines[first_nonempty + 1:]
        body_start = next((i for i, l in enumerate(rest_lines) if l.strip() and not l.strip().startswith('```')), None)
        if body_start is not None:
            candidate = rest_lines[body_start].strip().lstrip('✦•-*➜> ').strip()
            candidate = _DIRECT_PREFIX.sub('', candidate).replace('**', '').replace('||', '')
            if 8 <= len(candidate) <= max_direct:
                return candidate, '\n'.join(lines[first_nonempty:]).strip()
        return plain_all[:max_direct], '\n'.join(rest_lines).strip()
    # Normal flow: first 1-2 short non-code lines as the direct answer
    direct_clean = _DIRECT_PREFIX.sub('', head_line).lstrip('> ').replace('**', '').strip()
    direct_plain = re.sub(r'\|\|(.+?)\|\|', r'\1', direct_clean, flags=re.S)
    direct_plain = direct_plain.replace('`', '').strip()
    rest = '\n'.join(lines[first_nonempty + 1:]).strip()
    if len(direct_plain) > max_direct:
        # Cut cleanly at the first sentence boundary if available
        m = re.match(r'^(.{20,' + str(max_direct) + r'}?[.!?।])\s+(.*)$', direct_plain, re.S)
        if m:
            direct_plain = m.group(1).strip()
            remainder = direct_clean[len(m.group(1)):].strip()
            rest = (remainder + ('\n\n' + rest if rest else '')).strip()
        else:
            direct_plain = links.safe_cut(direct_plain, max_direct)
    return direct_plain, rest


def format_ask_body(text, max_chars=None):
    """Rich .ask body: structured collapsible blockquote with emoji headings, ✦ bullets,
    key-takeaway line, code blocks, subtle separators, and Telegram spoilers (<tg-spoiler>).
    Never leaves ASCII tables (|---|) or raw Markdown (##, ###, **, -)."""
    raw = (text or '').strip()
    if max_chars:
        raw = links.safe_cut(raw, max_chars)
    raw = SPOILER_MARK.sub(lambda m: markup.OPEN + m.group(1) + markup.CLOSE, raw)
    if raw.count('```') % 2:
        raw += '\n```'
    raw = re.sub(r'(?im)^(?:\W*(?:sources?|references?)\s*:.*)$', '', raw).strip()
    if not raw:
        return ''
    icons = ['🔷', '🔶', '🟣', '🟢', '🟡', '🔵']
    pieces = [(i % 2 == 1, part) for i, part in enumerate(re.split(r'(```.*?```)', raw, flags=re.S))]
    sections, cur = [], []
    for is_code, part in pieces:
        if is_code:
            code_html = links.render(part.strip('\n'))
            if code_html:
                cur.append(code_html)
            continue
        for ln in (x.strip() for x in part.splitlines()):
            if not ln:
                continue
            cleaned = _strip_ascii_table_line(ln)
            if cleaned is None:
                continue
            ln = cleaned
            if re.match(r'^#{1,6}\s+', ln):
                if cur:
                    sections.append(cur)
                icon = icons[len(sections) % len(icons)]
                heading_txt = _MD_HEADING.sub('', ln).replace('**', '').strip()
                cur = [f'<b>{icon} {links.render(heading_txt)}</b>']
            elif ln.startswith('> '):
                cur.append(f'💡 <b>{_escape_and_bold(ln[2:].strip())}</b>')
            elif re.match(r'(?i)^(?:note|tip|spoiler|caveat|bonus|extra)\s*:', ln):
                cur.append(f'<i><tg-spoiler>{_escape_and_bold(ln)}</tg-spoiler></i>')
            else:
                bm = _BULLET_LINE.match(ln)
                cur.append(f'✦ {_escape_and_bold(bm.group(1).strip())}' if bm else _escape_and_bold(ln))
    if cur:
        sections.append(cur)
    if not sections:
        return ''
    body_lines = []
    for idx, sec in enumerate(sections):
        if idx:
            body_lines.append('────────────')
        body_lines.extend(sec)
    joined = '<blockquote expandable>' + '\n'.join(body_lines) + '</blockquote>'
    return SPOILER_SPAN.sub(r'<tg-spoiler>\1</tg-spoiler>', joined)


def format_ask_message(head, text, max_chars=2800):
    """Build the signature AI response:
    1. Compact header
    2. Copyable <pre> code block containing the direct answer (1-2 short lines)
    3. Separate <blockquote expandable> with the structured AI explanation and spoilers."""
    direct, rest = split_direct_and_body(text)
    direct_block = ui.code_block(direct)
    body = format_ask_body(rest, max_chars=max_chars)
    parts = [head, direct_block] if head else [direct_block]
    if body:
        parts.append(body)
    return '\n'.join(parts)


async def send_ask(ev, head, text, footer=''):
    """Send the .ask answer as a SINGLE premium Telegram message:
    header -> 1–2 line <pre> direct answer -> separate <blockquote expandable> explanation."""
    message = format_ask_message(head, text, max_chars=2600)
    if len(message) > 3900:
        message = format_ask_message(head, text, max_chars=1600)
    if footer and len(message) + len(footer) < 4000:
        message = f'{message}\n{footer}'
    await ui.say(ev, message)


async def send_long(ev, head, text, quote=False, footer=''):
    pieces = [] if quote else [head]
    for para in text.split('\n'):
        for line in links.split_text(para.strip(), 1500):   # cut at spaces, so no link is split
            if line.startswith('## '):
                pieces.append(f'<b>{links.render(line[3:])}</b>')
                continue
            title, dash, rest = line.partition(' — ')
            if dash and len(title) <= 60:
                pieces.append(f'<b>{links.render(title)}</b> — {links.render(rest)}')
            else:
                pieces.append(links.render(line))
    pages = ['']
    for piece in pieces:
        if pages[-1] and len(pages[-1]) + len(piece) > 3500:
            pages.append('')
        gap = '\n' if piece.startswith(('✦', '➜')) else '\n\n'
        pages[-1] += (gap if pages[-1] else '') + piece
    if quote:
        # head (the question) is its own blockquote; the answer is split into blockquote pages
        pages = [f'<blockquote>{page}</blockquote>' for page in pages if page] or ['<blockquote>(empty)</blockquote>']
        await ui.say(ev, f'{head}\n{pages[0]}')
    else:
        await ui.say(ev, pages[0])
    for page in pages[1:]:   # the first page is already shown by ui.say
        plain, entities = markup.parse(page)
        await state.client.send_message(ev.chat_id, plain, formatting_entities=entities, link_preview=False)
    if footer:
        plain, entities = markup.parse(footer)
        await state.client.send_message(ev.chat_id, plain, formatting_entities=entities, link_preview=False)


async def send_sections(ev, head, text):
    """AI summary: starts with a crisp 1–2 line <pre> TL;DR code block, followed by separate
    category blockquotes and a Telegram spoiler for the chat highlight."""
    cleaned = text.replace('**', '').strip()
    groups = [g for g in re.split(r'\n\s*\n', cleaned) if g.strip()]
    direct_block = ''
    if groups and not groups[0].lstrip().startswith('## '):
        first_lines = [l.strip() for l in groups.pop(0).splitlines() if l.strip()]
        tldr = ' '.join(first_lines).lstrip('⚡ ').strip()
        if tldr:
            direct_block = ui.code_block(links.safe_cut(tldr, 180))
    blocks = []
    for group in groups:
        lines = []
        for raw in group.split('\n'):
            line = raw.strip()
            if line.startswith('## '):
                lines.append(f'<b>{links.render(line[3:])}</b>')
            elif 'moment of the chat' in line.lower():
                lines.append(f'🏆 <b>Moment:</b> <tg-spoiler>{links.render(re.sub(r"^🏆\s*moment of the chat\s*:\s*", "", line, flags=re.I))}</tg-spoiler>')
            elif line:
                lines.append(links.render(line))
        if lines:
            blocks.append('<blockquote>' + '\n'.join(lines) + '</blockquote>')
    pages = ['']
    for block in blocks:
        if pages[-1] and len(pages[-1]) + len(block) > 3400:
            pages.append('')
        pages[-1] += ('\n' if pages[-1] else '') + block
    first_parts = [head]
    if direct_block:
        first_parts.append(direct_block)
    if pages[0]:
        first_parts.append(pages[0])
    await ui.say(ev, '\n'.join(first_parts))
    for page in pages[1:]:
        plain, entities = markup.parse(page)
        await state.client.send_message(ev.chat_id, plain, formatting_entities=entities, link_preview=False)


def split_image(answer):
    """(answer without its IMAGE line, the picture subject or None). Other lines may follow the IMAGE line."""
    found = re.search(r'(?m)^\W*IMAGE:\s*(.+?)\s*$', answer)
    if not found:
        return answer, None
    title = found[1].strip(' "*_.')
    rest = (answer[:found.start()].rstrip() + '\n' + answer[found.end():].lstrip('\n')).strip()
    return rest, None if not title or title.upper() == 'NONE' else title


IMAGE_RULE = (' End with one extra line "IMAGE: <exact English Wikipedia article title>" naming the main person, '
              'place or thing the whole question is about, with its spelling corrected (for "who is narendara modi" '
              'write "IMAGE: Narendra Modi"). Never take a question word such as who or what as the name. '
              'Write "IMAGE: NONE" if there is no single clear subject or you are unsure.')
