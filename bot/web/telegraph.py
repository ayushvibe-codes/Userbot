"""Media upload commands:
- `.tgt` (`.telegraph`): turn the replied Telegram message into a telegra.ph page, keeping its formatting
  (bold, italic, links, code, quotes). Telegraph no longer accepts file uploads, so its photo, GIF, or MP4
  is uploaded to Catbox (permanent only) and the page shows it from there.
  Converts unsupported formats (WebP, AVIF, HEIC, BMP, etc.) to standard RGB JPEG first.
- `.tgm` (`.catbox`): upload replied media to Catbox (permanent) with automatic fallback to Litterbox (72h),
  returning a direct media URL (e.g. https://files.catbox.moe/xxxxx.jpg or https://litter.catbox.moe/xxxxx.jpg)
  that opens directly inside Telegram's in-app media viewer/browser.
"""
import asyncio
import html
import io
import json
import logging
import urllib.parse
import urllib.request
import uuid
from html.parser import HTMLParser

from PIL import Image
from telethon.extensions import html as tl_html

from bot.commands.registry import Command
from bot.core import links, settings, state, ui
from bot.web import net

log = logging.getLogger(__name__)

CATBOX_URL = 'https://catbox.moe/user/api.php'
LITTERBOX_URL = 'https://litterbox.catbox.moe/resources/internals/api.php'

MAX_BYTES = 5 * 2 ** 20           # size a converted picture is compressed to
DOWNLOAD_LIMIT = 25 * 2 ** 20     # safety cap for Telegram downloads in memory
ACCEPTED = {'image/jpeg', 'image/png', 'image/gif', 'video/mp4'}

EXT_FOR_MIME = {
    'image/jpeg': '.jpg',
    'image/png': '.png',
    'image/gif': '.gif',
    'image/webp': '.webp',
    'image/avif': '.avif',
    'image/heic': '.heic',
    'image/bmp': '.bmp',
    'video/mp4': '.mp4',
    'video/webm': '.webm',
    'video/quicktime': '.mov',
    'audio/mpeg': '.mp3',
    'audio/ogg': '.ogg',
}


def multipart_form(fields, files):
    """Build (body bytes, content_type) for multipart/form-data.
    fields: list of (name, value) strings.
    files:  list of (field_name, filename, mime, data_bytes)."""
    boundary = f'----WebKitFormBoundary{uuid.uuid4().hex[:16]}'
    chunks = []
    for name, value in fields:
        chunks.append(
            f'--{boundary}\r\n'
            f'Content-Disposition: form-data; name="{name}"\r\n\r\n'
            f'{value}\r\n'.encode('utf-8')
        )
    for field, filename, mime, data in files:
        chunks.append(
            f'--{boundary}\r\n'
            f'Content-Disposition: form-data; name="{field}"; filename="{filename}"\r\n'
            f'Content-Type: {mime}\r\n\r\n'.encode('utf-8')
        )
        chunks.append(data)
        chunks.append(b'\r\n')
    chunks.append(f'--{boundary}--\r\n'.encode('ascii'))
    body = b''.join(chunks)
    return body, f'multipart/form-data; boundary={boundary}'


MP4_BRANDS = (b'isom', b'iso2', b'iso3', b'iso4', b'iso5', b'iso6', b'mp41', b'mp42', b'M4V ', b'M4VP', b'avc1', b'dash')
HEIF_BRANDS = (b'avif', b'avis', b'heic', b'heix', b'heim', b'heis', b'hevc', b'hevx', b'mif1', b'msf1')


def sniff(data):
    """Detect real MIME type from magic bytes."""
    if data[:3] == b'\xff\xd8\xff':
        return 'image/jpeg'
    if data[:8] == b'\x89PNG\r\n\x1a\n':
        return 'image/png'
    if data[:6] in (b'GIF87a', b'GIF89a'):
        return 'image/gif'
    if data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        return 'image/webp'
    if data[:2] == b'BM':
        return 'image/bmp'
    if data[4:8] == b'ftyp':
        brand = data[8:12]
        if brand in (b'avif', b'avis'):
            return 'image/avif'
        if brand in HEIF_BRANDS:
            return 'image/heic'
        if brand in MP4_BRANDS:
            return 'video/mp4'
    return ''


def _to_rgb(img):
    """Flatten alpha/palette modes cleanly onto a white background so JPEG never errors or turns black."""
    if img.mode in ('RGBA', 'LA'):
        bg = Image.new('RGB', img.size, (255, 255, 255))
        bg.paste(img, mask=img.split()[-1])
        return bg
    if img.mode == 'P':
        rgba = img.convert('RGBA')
        bg = Image.new('RGB', rgba.size, (255, 255, 255))
        bg.paste(rgba, mask=rgba.split()[-1])
        return bg
    return img.convert('RGB')


def to_jpeg(data, max_bytes=MAX_BYTES):
    """Re-encode any PIL-readable image to a clean standard RGB JPEG within max_bytes."""
    try:
        with Image.open(io.BytesIO(data)) as raw:
            rgb = _to_rgb(raw)
    except Exception as e:
        raise ValueError('that file is not a picture Telegraph accepts') from e
    for quality in (92, 82, 72, 60):
        buf = io.BytesIO()
        rgb.save(buf, 'JPEG', quality=quality, optimize=True)
        if buf.tell() <= max_bytes:
            return buf.getvalue()
    rgb.thumbnail((2048, 2048), Image.Resampling.LANCZOS)
    for quality in (85, 72, 58):
        buf = io.BytesIO()
        rgb.save(buf, 'JPEG', quality=quality, optimize=True)
        if buf.tell() <= max_bytes:
            return buf.getvalue()
    raise ValueError('the picture is still over 5 MB after compressing it')


def ready(data, mime):
    """(bytes, mime) a Telegraph page can display.
    JPEG, PNG, GIF and MP4 are kept as they are; any other picture becomes a standard RGB JPEG."""
    real = sniff(data)
    if real in ACCEPTED:
        return data, real
    if not real and mime == 'video/mp4':
        return data, mime
    return to_jpeg(data), 'image/jpeg'


def _post_multipart(url, body, content_type, timeout=60):
    req = urllib.request.Request(
        url,
        data=body,
        method='POST',
        headers={
            'Content-Type': content_type,
            'Content-Length': str(len(body)),
            'User-Agent': net.BROWSER_UA,
            'Accept': 'text/plain, */*',
        },
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode('utf-8', 'ignore').strip()


def upload_catbox(data, filename, mime, fallback=True):
    """Upload media to Catbox (permanent), falling back to Litterbox (72h).
    Returns a direct media URL (e.g. https://files.catbox.moe/xxxxx.jpg or https://litter.catbox.moe/xxxxx.jpg)."""
    errors = []
    # Attempt 1: Catbox (permanent direct link)
    try:
        body, content_type = multipart_form([('reqtype', 'fileupload')], [('fileToUpload', filename, mime, data)])
        res = _post_multipart(CATBOX_URL, body, content_type)
        if res.startswith('https://'):
            return res, 'Catbox'
        errors.append(f'Catbox: {res[:100]}')
    except Exception as e:
        log.warning('Catbox upload failed, falling back to Litterbox: %s', e)
        errors.append(f'Catbox: {e}')

    if not fallback:
        raise ValueError(errors[0][:240])

    # Attempt 2: Litterbox (72h direct link fallback)
    try:
        body, content_type = multipart_form(
            [('reqtype', 'fileupload'), ('time', '72h')],
            [('fileToUpload', filename, mime, data)],
        )
        res = _post_multipart(LITTERBOX_URL, body, content_type)
        if res.startswith('https://'):
            return res, 'Litterbox (72h)'
        errors.append(f'Litterbox: {res[:100]}')
    except Exception as e:
        errors.append(f'Litterbox: {e}')

    raise ValueError('; '.join(errors)[:240] or 'upload failed')


def _mime_of(message):
    if message.photo:
        return 'image/jpeg'
    if message.document:
        return (message.document.mime_type or '').split(';', 1)[0].strip().lower()
    return ''


def _filename_for(message, data, mime):
    real = sniff(data) or mime
    ext = EXT_FOR_MIME.get(real)
    if not ext:
        name = getattr(getattr(message, 'file', None), 'name', '') or ''
        if '.' in name:
            ext = '.' + name.rsplit('.', 1)[-1].lower()[:6]
        else:
            ext = '.bin'
    return f'media{ext}', real


class _Tree(HTMLParser):
    """Telegram's HTML (from Telethon) as a tree. Tags Telegraph cannot use are dropped and their text kept."""
    KEEP = {'a', 'b', 'strong', 'i', 'em', 's', 'u', 'code', 'pre', 'blockquote'}
    RENAME = {'b': 'strong', 'i': 'em', 'strike': 's', 'del': 's', 'ins': 'u'}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.root = {'raw': None, 'tag': None, 'attrs': {}, 'children': []}
        self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        if tag == 'br':
            self.stack[-1]['children'].append({'raw': 'br', 'tag': 'br', 'attrs': {}, 'children': []})
            return
        href = dict(attrs).get('href') if tag == 'a' else None
        keep = tag in self.KEEP and (tag != 'a' or bool(href))
        node = {'raw': tag, 'tag': self.RENAME.get(tag, tag) if keep else None,
                'attrs': {'href': href} if keep and href else {}, 'children': []}
        self.stack[-1]['children'].append(node)
        self.stack.append(node)

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, 0, -1):
            if self.stack[i]['raw'] == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        self.stack[-1]['children'].append(data)


def _flatten(children):
    """Children with the untagged wrappers removed (their text and tags move up one level)."""
    out = []
    for c in children:
        if isinstance(c, str):
            out.append(c)
        elif c['tag'] is None:
            out.extend(_flatten(c['children']))
        else:
            out.append(c)
    return out


def _text(children):
    return ''.join(c if isinstance(c, str) else _text(c['children']) for c in _flatten(children))


def _inline(children):
    """Inline content for Telegraph; line breaks inside become <br>."""
    nodes = []
    for c in _flatten(children):
        if isinstance(c, str):
            for i, part in enumerate(c.split('\n')):
                if i:
                    nodes.append({'tag': 'br', 'children': []})
                if part:
                    nodes.append(part)
        else:
            nodes.append(_node(c))
    return nodes


def _node(c):
    if c['tag'] == 'br':
        return {'tag': 'br', 'children': []}
    if c['tag'] == 'pre':
        return {'tag': 'pre', 'children': [_text(c['children'])]}
    node = {'tag': c['tag'], 'children': _inline(c['children'])}
    if c['attrs']:
        node['attrs'] = c['attrs']
    return node


def _paragraphs(children):
    """Top-level text becomes paragraphs, one per line. Quotes and code blocks stay as they are."""
    blocks, buf = [], []

    def flush():
        if any(not (isinstance(x, str) and not x.strip()) for x in buf):
            blocks.append({'tag': 'p', 'children': list(buf)})
        buf.clear()

    for c in _flatten(children):
        if isinstance(c, str):
            for i, part in enumerate(c.split('\n')):
                if i:
                    flush()
                if part:
                    buf.append(part)
        elif c['tag'] in ('blockquote', 'pre'):
            flush()
            blocks.append(_node(c))
        else:
            buf.append(_node(c))
    flush()
    return blocks


TELEGRAPH_API = 'https://api.telegra.ph/'


def _api(method, **fields):
    body = urllib.parse.urlencode(fields).encode()
    req = urllib.request.Request(TELEGRAPH_API + method, data=body, method='POST', headers={
        'User-Agent': net.BROWSER_UA, 'Content-Type': 'application/x-www-form-urlencoded'})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            payload = json.loads(r.read())
    except (OSError, ValueError) as e:
        raise ValueError(f'could not reach Telegraph ({e})') from e
    if not payload.get('ok'):
        raise ValueError(f'Telegraph: {payload.get("error", "unknown error")}')
    return payload['result']


def _token(fresh=False):
    """The Telegraph account token, created once and kept in the bot's settings."""
    token = settings.CONFIG.get('telegraph_token')
    if fresh or not token:
        token = _api('createAccount', short_name='Userbot', author_name='Userbot')['access_token']
        settings.CONFIG['telegraph_token'] = token
        settings.save_cfg(settings.CONFIG)
    return token


def create_page(title, nodes):
    """Publish nodes as a Telegraph page and return its address."""
    content = json.dumps(nodes, ensure_ascii=False)
    if len(content.encode('utf-8')) > 60000:
        raise ValueError('that message is too long for one Telegraph page')
    for attempt in range(2):
        try:
            result = _api('createPage', access_token=_token(fresh=attempt > 0), title=title,
                          author_name='Userbot', content=content, return_content='false')
            return result['url']
        except ValueError as e:
            if attempt or 'ACCESS_TOKEN_INVALID' not in str(e):
                raise


def _title_of(raw):
    first = next((ln.strip() for ln in (raw or '').splitlines() if ln.strip()), '')
    return first[:80] or 'Telegram message'


async def tgt_cmd(ev):
    """.tgt (or .telegraph): reply to a message. Its text keeps its formatting, and its photo, GIF or MP4 goes into the page."""
    reply = await ev.get_reply_message()
    usage = ui.card('Usage', ['Reply to a message with <code>.tgt</code> to make a Telegraph page from it'])
    if reply is None:
        return await ui.say(ev, usage, 6)
    raw = reply.raw_text or ''
    media = reply.photo or reply.document
    if not raw.strip() and not media:
        return await ui.say(ev, usage, 6)
    mime = _mime_of(reply) if media else ''
    if media and not (mime in ACCEPTED or mime.startswith('image/')):
        return await ui.say(ev, ui.card('Telegraph failed', ['That file type cannot go to Telegraph']), 8)
    if media and (getattr(reply.file, 'size', 0) or 0) > DOWNLOAD_LIMIT:
        return await ui.say(ev, ui.card('Telegraph failed', ['That file is over 25 MB']), 8)
    body_html = tl_html.unparse(raw, reply.entities or [])

    async def job():
        media_nodes = []
        if media:
            data = await state.client.download_media(reply, bytes)
            if not data:
                raise ValueError('could not download that file')
            prepared, final_mime = await asyncio.to_thread(ready, data, mime or 'image/jpeg')
            # permanent host only: a 72h link would leave the page without its picture
            url, _ = await asyncio.to_thread(
                upload_catbox, prepared, 'media' + EXT_FOR_MIME[final_mime], final_mime, False)
            tag = 'video' if final_mime.startswith('video/') else 'img'
            media_nodes = [{'tag': 'figure', 'children': [{'tag': tag, 'attrs': {'src': url}, 'children': []}]}]
        tree = _Tree()
        tree.feed(body_html)
        tree.close()
        nodes = media_nodes + _paragraphs(tree.root['children'])
        if not nodes:
            raise ValueError('nothing to publish')
        return await asyncio.to_thread(create_page, _title_of(raw), nodes)

    try:
        link = await ui.with_progress(ev, 'Creating Telegraph page', job())
    except Exception as e:
        log.error('Telegraph page failed', exc_info=True, extra={'task': '.tgt'})
        return await ui.say(ev, ui.card('Telegraph failed', [html.escape(links.visible_text(str(e))[:300], False)]), 10)
    text_html = f'{ui.heading("Telegraph", icon="📰")}\n<a href="{html.escape(link)}">Open on Telegraph</a>'
    try:
        from bot.core import markup
        plain, entities = markup.parse(text_html)
        await state.client.send_message(
            ev.chat_id,
            plain,
            formatting_entities=entities,
            reply_to=ev.reply_to_msg_id,
            link_preview=True,
        )
        try:
            await ev.delete()
        except Exception:
            pass
    except Exception:
        await ui.say(ev, text_html, 0, preview=True)


async def tgm_cmd(ev):
    """.tgm (or .catbox): upload replied media to Catbox / Litterbox and return a direct viewable media URL."""
    reply = await ev.get_reply_message()
    if reply is None or not reply.media:
        return await ui.say(ev, ui.card('Usage', ['Reply to a photo, GIF, video, or file with <code>.tgm</code>']), 6)
    size = getattr(reply.file, 'size', 0) or 0
    if size > DOWNLOAD_LIMIT:
        return await ui.say(ev, ui.card('Upload failed', ['That file is over 25 MB']), 8)

    async def job():
        data = await state.client.download_media(reply, bytes)
        if not data:
            raise ValueError('could not download that file')
        mime = _mime_of(reply) or 'application/octet-stream'
        filename, real_mime = _filename_for(reply, data, mime)
        return await asyncio.to_thread(upload_catbox, data, filename, real_mime)

    try:
        url, host = await ui.with_progress(ev, 'Uploading to Catbox', job())
    except Exception as e:
        log.error('Catbox/Litterbox upload failed', exc_info=True, extra={'task': '.tgm'})
        return await ui.say(ev, ui.card('Upload failed', [html.escape(str(e)[:300], False)]), 10)
    await ui.say(ev, ui.card(f'{host}', [f'<a href="{html.escape(url)}">{html.escape(url)}</a>']), 0, preview=True)


COMMANDS = [
    Command(('tgt', 'telegraph'), tgt_cmd, '.tgt  ·  .telegraph', 'upload replied media to Telegraph', 'Utilities',
            guide='reply to a photo with .tgt'),
    Command(('tgm', 'catbox'), tgm_cmd, '.tgm  ·  .catbox', 'upload replied media to Catbox / Litterbox', 'Utilities',
            guide='reply to a photo or video with .tgm'),
]
