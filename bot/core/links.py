"""Links in AI and search answers.

A link is always written as a hyperlink labelled with its domain (for example "python.org"), so no raw address,
"www." or "https://" text is ever shown. Plain text that carries a URL (a title, a caption, an error) is shown with
the same domain labels through visible_text().

Telegram links a bare URL in plain text by itself, but never inside <code> or <pre>. So this module writes the
links out explicitly. A URL inside `code` or a ``` block is taken out of the monospace and shown as a link, and
the rest of the block stays monospace. Answers are cut and split only at spaces, never inside a URL.
"""
import html
import re
import urllib.parse

BARE = re.compile(r'(?:https?://|www\.)[^\s<>"\'`\[\]]+', re.I)
COMBINED = re.compile(r'\[([^\]\n]{1,200})\]\((https?://[^\s)]+)\)|' + BARE.pattern, re.I)
FENCE = re.compile(r'```[^\n`]*\n?(.*?)```', re.S)
INLINE = re.compile(r'`([^`\n]+)`')
BOLD = re.compile(r'(?<![A-Za-z0-9*])\*\*(?=[^\s*])([^\n]+?)(?<=[^\s*])\*\*(?![A-Za-z0-9*])')
ITALIC_TO_BOLD = re.compile(r'(?<![A-Za-z0-9*])\*(?=[^\s*])([^\n*]+?)(?<=[^\s*])\*(?![A-Za-z0-9*])')
CODE_HTML = re.compile(r'(<pre>.*?</pre>|<code>.*?</code>)', re.S)
TRAILING = '.,;:!?*_\'"'


def clean(url):
    """Drop the punctuation that ends a sentence after a URL, keeping a ')' that belongs to the URL."""
    while True:
        new = url.rstrip(TRAILING)
        if new.endswith(')') and new.count(')') > new.count('('):
            new = new[:-1]
        if new == url:
            return url
        url = new


_COMPOUND_TLDS = ('.co.uk', '.org.uk', '.ac.uk', '.gov.uk', '.com.au', '.net.au', '.co.in', '.org.in', '.co.jp', '.com.br')


def source_name(url_or_host):
    """Clean display name for a source URL/domain: strips www. and all TLD extensions
    (e.g., 'https://www.wallpaperalchemy.com/pic' -> 'Wallpaperalchemy')."""
    raw = (url_or_host or '').strip()
    if not raw:
        return 'Source'
    if '://' in raw or raw.lower().startswith('www.'):
        target = raw if '://' in raw else 'https://' + raw
        host = urllib.parse.urlsplit(target).hostname or raw
    else:
        host = raw.split('/', 1)[0].split('?', 1)[0]
    host = host.strip().lower()
    if host.startswith('www.'):
        host = host[4:]
    # Strip known compound TLDs first
    for ext in _COMPOUND_TLDS:
        if host.endswith(ext) and len(host) > len(ext):
            host = host[:-len(ext)]
            break
    else:
        # Strip standard TLD (.com, .net, .org, .io, etc.)
        if '.' in host:
            host = host.rsplit('.', 1)[0]
    # Remove any remaining subdomains like m., en., images., cdn.
    parts = [p for p in host.split('.') if p and p not in ('m', 'en', 'images', 'img', 'cdn', 'static', 'upload', 'api', 'media', 'i', 'www')]
    name = parts[-1] if parts else host
    name = re.sub(r'[-_]+', ' ', name).strip()
    if not name:
        return 'Source'
    return name[:1].upper() + name[1:] if name.islower() else name


def label_of(url):
    """Clean display name a link points to, with 'www.' and domain extensions removed."""
    return source_name(url)


def _link(url, label):
    return f'<a href="{html.escape(url)}">{html.escape(label, False)}</a>'


def _segment(text, wrap=None):
    """HTML for one stretch of text: escaped, with links written in. wrap is 'code', 'pre' or None."""
    out, pos = [], 0

    def emit(chunk):
        if chunk:
            escaped = html.escape(chunk, False)
            if wrap == 'pre':
                out.append(f'<pre><code>{escaped}</code></pre>')
            elif wrap:
                out.append(f'<{wrap}>{escaped}</{wrap}>')
            else:
                out.append(escaped)

    pattern = BARE if wrap else COMBINED   # Markdown [label](url) is only read outside code
    for m in pattern.finditer(text):
        emit(text[pos:m.start()])
        pos = m.end()
        if wrap is None and m.group(1) is not None:
            out.append(_link(m.group(2), label_of(m.group(2)) if m.group(1).lower().startswith(('http', 'www.')) else m.group(1)))
            continue
        found = clean(m.group(0))
        if len(found) <= len('www.x'):
            emit(m.group(0))
            continue
        url = found if found.lower().startswith(('http://', 'https://')) else 'https://' + found
        out.append(_link(url, label_of(url)))
        emit(m.group(0)[len(found):])   # the punctuation after the link stays as text
    emit(text[pos:])
    return ''.join(out)


def _inline(text):
    out, pos = [], 0
    for m in INLINE.finditer(text):
        out.append(_segment(text[pos:m.start()]))
        out.append(_segment(m.group(1), 'code'))
        pos = m.end()
    out.append(_segment(text[pos:]))
    return ''.join(out)


def render(text):
    """Telegram HTML for an answer's text. Plain text, `code` and ``` blocks are all kept. Every link is a
    hyperlink labelled with its domain, so no address is ever shown as text."""
    out, pos = [], 0
    for m in FENCE.finditer(text):
        out.append(_inline(text[pos:m.start()]))
        block = m.group(1).strip('\n')
        if block:
            out.append(_segment(block, 'pre'))
        pos = m.end()
    out.append(_inline(text[pos:]))
    return bold(''.join(out))


def bold(markup_text):
    """Markdown **bold** and *italic-style emphasis* as real bold, everywhere except inside code."""
    def _conv(part):
        part = BOLD.sub(r'<b>\1</b>', part)
        return ITALIC_TO_BOLD.sub(r'<b>\1</b>', part)
    return ''.join(part if i % 2 else _conv(part) for i, part in enumerate(CODE_HTML.split(markup_text)))


def _domain_for(match):
    found = clean(match.group(0))
    if len(found) <= len('www.x'):
        return match.group(0)
    url = found if found.lower().startswith(('http://', 'https://')) else 'https://' + found
    return label_of(url) + match.group(0)[len(found):]


def visible_text(text):
    """The text with every URL in it replaced by its domain, as plain text (not HTML). For titles, captions and
    messages, where a link cannot be written in: the address itself is never shown."""
    return BARE.sub(_domain_for, text or '')


def _cut_point(text, limit):
    """Where to cut text to fit limit: at a space when one is near, and never inside a URL."""
    cut = limit
    space = max(text.rfind(' ', 0, limit), text.rfind('\n', 0, limit))
    if space > limit // 2:
        cut = space
    for m in BARE.finditer(text):
        if m.start() < cut < m.end() and m.start() > 0:
            cut = m.start()
    return cut if cut > 0 else limit


def safe_cut(text, limit):
    """text shortened to limit characters, ending with … when it was cut. Never cuts a URL in half."""
    if len(text) <= limit:
        return text
    return text[:_cut_point(text, limit)].rstrip() + '…'


def split_text(text, size):
    """Pieces of at most size characters. Breaks only at spaces or line ends, never inside a URL."""
    parts = []
    while len(text) > size:
        cut = _cut_point(text, size)
        parts.append(text[:cut])
        text = text[cut:].lstrip()
    parts.append(text)
    return [p for p in parts if p]
