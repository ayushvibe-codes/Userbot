"""AI pictures: .gen <prompt>, made with Cloudflare Workers AI. Sent as a reply to a photo, it edits that photo.

The model takes a multipart form, so the prompt is sent as a form field. The picture is sent as a photo.
Telegram compresses photos, so a picture Telegram cannot take as a photo is first saved as a high-quality JPEG.

Cloudflare's free daily allowance is tracked here: how many pictures were made today, how many failed, and
whether the allowance has run out. When it has, .gen says so until 00:00 UTC, when the allowance resets.
"""
import asyncio
import base64
import html
import io
import json
import logging
import os
import shutil
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import datetime, timezone

from PIL import Image, ImageOps
from telethon import types

from bot.commands.registry import Command
from bot.core import settings, state, ui
from bot.web import pictures

log = logging.getLogger(__name__)

CLOUDFLARE_IMAGE_MODEL = os.environ.get('CLOUDFLARE_IMAGE_MODEL', '').strip() or '@cf/black-forest-labs/flux-2-klein-4b'
PROMPT_MAX = 1000
TIMEOUT = 120
INPUT_SIDE = 511          # Cloudflare wants reference pictures smaller than 512x512
OUTPUT_SIDE = 1024        # longest side of an edited picture
SOURCE_MAX = 20_000_000   # largest replied file that is downloaded for editing
USAGE_FILE = settings.DATA + '/imagegen_usage.json'
ALLOWANCE_WORDS = ('neuron', 'allocation', 'daily')   # Cloudflare's wording when the free allowance is used up

_LOCK = threading.Lock()


class GenError(Exception):
    pass


class AllowanceHit(GenError):
    """Cloudflare's free daily allowance is used up."""


def _http_message(e):
    """'HTTP 400: message' from a failed request. The token is never part of it."""
    try:
        body = json.loads(e.read() or b'{}')
    except Exception:
        body = {}
    message = ''
    if isinstance(body, dict):
        err = body.get('error')
        if isinstance(err, dict):
            message = str(err.get('message', ''))
        elif isinstance(body.get('errors'), list) and body['errors'] and isinstance(body['errors'][0], dict):
            message = str(body['errors'][0].get('message', ''))
    return f'HTTP {e.code}' + (f': {message[:200]}' if message else '')


def multipart_body(fields, files=None):
    """(body bytes, content type) for a multipart/form-data request. files maps a field name to JPEG bytes."""
    boundary = uuid.uuid4().hex
    chunks = []
    for name, value in fields.items():
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'.encode('utf-8'))
        chunks.append(str(value).encode('utf-8') + b'\r\n')
    for name, data in (files or {}).items():
        chunks.append((f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; filename="{name}.jpg"\r\n'
                       'Content-Type: image/jpeg\r\n\r\n').encode('ascii'))
        chunks.append(data + b'\r\n')
    chunks.append(f'--{boundary}--\r\n'.encode('ascii'))
    return b''.join(chunks), f'multipart/form-data; boundary={boundary}'


# ---- the photo to edit ----

def prepare_source(data):
    """(small JPEG to send, width, height to ask for). The output keeps the photo's shape."""
    with Image.open(io.BytesIO(data)) as opened:
        img = ImageOps.exif_transpose(opened).convert('RGBA')
    flat = Image.new('RGB', img.size, 'white')
    flat.paste(img, mask=img.getchannel('A'))
    scale = OUTPUT_SIDE / max(flat.size)
    width, height = (max(256, round(side * scale / 16) * 16) for side in flat.size)
    flat.thumbnail((INPUT_SIDE, INPUT_SIDE), Image.LANCZOS)
    buf = io.BytesIO()
    flat.save(buf, 'JPEG', quality=92)
    return buf.getvalue(), width, height


def _is_picture(msg):
    """A photo, an image file or a still sticker."""
    if msg is None:
        return False
    if getattr(msg, 'photo', None):
        return True
    mime = getattr(getattr(msg, 'document', None), 'mime_type', '') or ''
    return mime.startswith('image/') and mime != 'image/gif'


# ---- daily usage ----

def _today():
    return datetime.now(timezone.utc).strftime('%Y-%m-%d')


def _load():
    """Today's counts. Yesterday's counts are dropped: the allowance resets at 00:00 UTC."""
    try:
        with open(USAGE_FILE, encoding='utf-8') as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = None
    if not isinstance(data, dict) or data.get('day') != _today():
        data = {'day': _today(), 'made': 0, 'failed': 0, 'allowance_used_up': False}
    return data


def _save(data):
    try:
        os.makedirs(os.path.dirname(USAGE_FILE), exist_ok=True)
        tmp = USAGE_FILE + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        os.replace(tmp, USAGE_FILE)
    except OSError:
        log.warning('Could not save the image usage counts', exc_info=True)


def cloudflare_today():
    with _LOCK:
        return _load()


def _count(outcome):
    """outcome: 'made', 'failed', or 'allowance' (the free daily allowance is used up)."""
    with _LOCK:
        data = _load()
        if outcome == 'allowance':
            data['allowance_used_up'] = True
        else:
            data[outcome] = data.get(outcome, 0) + 1
        _save(data)


# ---- Cloudflare Workers AI ----

def _cloudflare_keys():
    return os.environ.get('CLOUDFLARE_ACCOUNT_ID', '').strip(), os.environ.get('CLOUDFLARE_API_TOKEN', '').strip()


def cloudflare_picture(account, token, prompt, source=None):
    """The picture bytes from Cloudflare Workers AI. Raises AllowanceHit or GenError with a readable reason."""
    url = ('https://api.cloudflare.com/client/v4/accounts/' + urllib.parse.quote(account, safe='') +
           '/ai/run/' + urllib.parse.quote(CLOUDFLARE_IMAGE_MODEL, safe='/@'))
    fields, files = {'prompt': prompt}, {}
    if source:
        files['input_image_0'], fields['width'], fields['height'] = prepare_source(source)
    body, content_type = multipart_body(fields, files)
    req = urllib.request.Request(url, data=body,
                                 headers={'Authorization': f'Bearer {token}', 'Content-Type': content_type})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            kind, raw = r.headers.get('Content-Type', ''), r.read()
    except urllib.error.HTTPError as e:
        message = _http_message(e)
        if e.code == 429 or any(w in message.lower() for w in ALLOWANCE_WORDS):
            raise AllowanceHit(message) from e
        raise GenError(message) from e
    except OSError as e:
        raise GenError(f'could not connect ({e})') from e
    if kind.lower().startswith('image/'):
        return raw
    try:
        payload = json.loads(raw)
    except ValueError:
        raise GenError('Cloudflare returned neither a picture nor JSON') from None
    if not isinstance(payload, dict):
        raise GenError('Cloudflare returned an unexpected answer')
    image = (payload.get('result') or {}).get('image')
    if not image:
        message = str((payload.get('errors') or [{}])[0].get('message', 'no picture')) if payload.get('errors') else 'no picture'
        if any(w in message.lower() for w in ALLOWANCE_WORDS):
            raise AllowanceHit(message)
        raise GenError(f'Cloudflare returned no picture ({message[:200]})')
    return base64.b64decode(image)


def generate(prompt, report, source=None):
    """(bytes, file extension, label) for the picture. report(line) is called before the attempt.
    Raises GenError with the reason when no picture was made."""
    account, token = _cloudflare_keys()
    if not (account and token):
        raise GenError('Cloudflare is not set. Add CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN in Render')
    if cloudflare_today()['allowance_used_up']:
        raise GenError('The Cloudflare daily allowance is used up. It resets at 00:00 UTC')
    label = f'Cloudflare Workers AI · {CLOUDFLARE_IMAGE_MODEL}'
    report(label)
    try:
        data = cloudflare_picture(account, token, prompt, source)
        ext = pictures.image_ext(data)
    except AllowanceHit as e:
        _count('allowance')
        raise GenError(f'The Cloudflare daily allowance is used up, it resets at 00:00 UTC ({e})') from e
    except Exception as e:
        _count('failed')
        log.info('Cloudflare image attempt failed: %s', e)
        raise GenError(str(e)) from e
    _count('made')
    return data, ext, label


def status_lines():
    """The image line for .key status: whether Cloudflare is set, and today's count."""
    account, token = _cloudflare_keys()
    if not (account and token):
        return ['Image generation', '  Cloudflare   not set (CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN)']
    usage = cloudflare_today()
    state_text = 'allowance used up until 00:00 UTC' if usage['allowance_used_up'] else 'ok'
    model = CLOUDFLARE_IMAGE_MODEL.rsplit('/', 1)[-1]
    return ['Image generation',
            f'  Cloudflare   {model} · today {usage["made"]} made, {usage["failed"]} failed · {state_text}']


# ---- the command ----

def _caption(prompt, title='Image Generated ⚡'):
    """'Image Generated ⚡' in bold, and the prompt in a blockquote that starts collapsed. Built as entities, so the
    prompt is plain text and cannot break the formatting."""
    text = title + '\n' + prompt[:200]
    entities = [types.MessageEntityBold(0, ui.units(title)),
                types.MessageEntityBlockquote(ui.units(title) + 1, ui.units(prompt[:200]), collapsed=True)]
    return text, entities


async def gen_cmd(ev):
    """.gen prompt [hd]; as a reply to a photo, the prompt says how to change it. hd sends the original file, uncompressed, instead of a photo."""
    hd, prompt = pictures.take_hd(ui.arg_of(ev))
    prompt = prompt[:PROMPT_MAX]
    reply = await ev.get_reply_message()
    editing = _is_picture(reply)
    if editing and not prompt:
        return await ui.say(ev, ui.card('Usage', ['Say what to change: <code>.gen make it a snowy night</code>']), 8)
    if not prompt:
        prompt = ' '.join((reply.raw_text or '').split())[:PROMPT_MAX] if reply else ''
    if not prompt:
        return await ui.say(ev, ui.card('Usage', ['<code>.gen a red fox in fresh snow</code>']), 8)
    async def make():
        source = None
        if editing:
            if (getattr(getattr(reply, 'file', None), 'size', 0) or 0) > SOURCE_MAX:
                raise GenError('That picture is too large to edit')
            source = await reply.download_media(bytes)
            if not source:
                raise GenError('Could not download that picture')
        return await asyncio.to_thread(generate, prompt, lambda line: None, source)

    try:
        data, ext, _ = await ui.with_progress(ev, 'Editing image' if editing else 'Generating image', make())
    except Exception as e:
        return await ui.say(ev, ui.card('Generation failed', [html.escape(str(e)[:400], False)]), 12)
    tmp = tempfile.mkdtemp()
    try:
        path = os.path.join(tmp, 'generated' + ext)
        with open(path, 'wb') as f:
            f.write(data)
        # a photo (converted to a high-quality JPEG only if Telegram needs that), or the original file with hd
        path = pictures.real_path(path) if hd else pictures.photo_ready(path)
        text, entities = _caption(prompt, 'Image Edited ⚡' if editing else 'Image Generated ⚡')
        await state.client.send_file(ev.chat_id, path, caption=text, formatting_entities=entities,
                                     reply_to=ev.reply_to_msg_id, force_document=hd)
        await ev.delete()
    except Exception as e:
        log.error('Generated image could not be uploaded', exc_info=True, extra={'task': '.gen'})
        await ui.say(ev, ui.card('Upload failed', [html.escape(str(e)[:300], False)]), 12)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


COMMANDS = [
    Command(('gen',), gen_cmd, '.gen prompt [hd]', 'make an image, or edit a replied photo', 'AI and search',
            guide='.gen a red fox in fresh snow  ·  .gen a red fox hd  ·  reply to a photo: .gen add sunglasses'),
]
