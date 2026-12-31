"""AI video: .vid <prompt>, made with LTX-2.3 Fast on fal.ai (FAL_KEY). Sent as a reply to a picture, it animates it.

Every clip costs fal credit, so the settings are the cheapest these models offer (6 seconds, 1080p, with audio),
a prompt must be typed, and a job that is stopped or times out is cancelled on fal.
"""
import asyncio
import html
import io
import logging
import os
import shutil
import tempfile
import urllib.request

from PIL import Image, ImageOps
from telethon import types

from bot.ai import imagegen
from bot.commands.registry import Command
from bot.core import state, ui

log = logging.getLogger(__name__)

TEXT_MODEL = 'fal-ai/ltx-2.3/text-to-video/fast'
IMAGE_MODEL = 'fal-ai/ltx-2.3/image-to-video/fast'
SETTINGS = {'duration': 6, 'resolution': '1080p', 'generate_audio': True}   # 1080p is the lowest these models have
PROMPT_MAX = 2000
TIMEOUT = 600               # seconds for queueing and generating
DOWNLOAD_TIMEOUT = 120
VIDEO_MAX = 100_000_000     # largest result that is downloaded
SOURCE_SIDE = 1920          # longest side of the picture that is uploaded

_client = (None, None)      # (key, client), reused so connections are not opened for every clip


class VidError(Exception):
    pass


def _fal(key):
    global _client
    if _client[0] != key:
        import fal_client   # loaded on first use: most runs never make a video
        _client = (key, fal_client.AsyncClient(key=key))
    return _client[1]


def prepare_source(data):
    """(JPEG to upload, width, height). Upright, on white, and no larger than the video needs."""
    with Image.open(io.BytesIO(data)) as opened:
        img = ImageOps.exif_transpose(opened).convert('RGBA')
    flat = Image.new('RGB', img.size, 'white')
    flat.paste(img, mask=img.getchannel('A'))
    flat.thumbnail((SOURCE_SIDE, SOURCE_SIDE), Image.LANCZOS)
    buf = io.BytesIO()
    flat.save(buf, 'JPEG', quality=92)
    return buf.getvalue(), flat.width, flat.height


def _reason(e):
    """A readable line for a failed request."""
    import fal_client
    if not isinstance(e, fal_client.FalClientHTTPError):
        return str(e) or type(e).__name__
    detail = e.message
    if isinstance(detail, list):   # validation and content-policy errors: [{'msg': ..., ...}]
        detail = '; '.join(str(d.get('msg', d)) if isinstance(d, dict) else str(d) for d in detail)
    hint = {401: 'Check FAL_KEY. ', 403: 'Check FAL_KEY and your fal balance. ', 429: 'fal rate limit. '}
    return f'{hint.get(e.status_code, "")}HTTP {e.status_code}: {detail}'


async def _cancel(handle):
    try:
        await handle.cancel()
    except Exception:
        log.info('Could not cancel the fal video job', exc_info=True)


async def request_video(key, prompt, source=None):
    """The 'video' object of the result (url, and usually width, height, duration). source is a JPEG to animate."""
    client = _fal(key)
    model, arguments = TEXT_MODEL, {'prompt': prompt, **SETTINGS}
    if source:
        model = IMAGE_MODEL
        arguments['image_url'] = await client.upload(source, 'image/jpeg', file_name='source.jpg')
    handle = await client.submit(model, arguments, start_timeout=TIMEOUT)
    try:
        result = await asyncio.wait_for(handle.get(), TIMEOUT)
    except asyncio.TimeoutError:
        await _cancel(handle)
        raise VidError(f'No video after {TIMEOUT // 60} minutes, the job was cancelled') from None
    except asyncio.CancelledError:   # .stop
        await _cancel(handle)
        raise
    video = result.get('video') if isinstance(result, dict) else None
    if not isinstance(video, dict) or not str(video.get('url', '')).startswith('https://'):
        raise VidError('fal returned no video')
    return video


def download(url):
    """The MP4 bytes of the finished video."""
    with urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT) as r:
        data = r.read(VIDEO_MAX + 1)
    if not data:
        raise VidError('The video file is empty')
    if len(data) > VIDEO_MAX:
        raise VidError('The video is too large to download')
    return data


def _attributes(video, size):
    """Without these, Telegram shows the clip as a 0-second square. size is used when fal leaves them out."""
    return [types.DocumentAttributeVideo(
        duration=float(video.get('duration') or SETTINGS['duration']),
        w=int(video.get('width') or size[0]), h=int(video.get('height') or size[1]),
        supports_streaming=True)]


async def vid_cmd(ev):
    """.vid prompt; as a reply to a picture, the prompt says how to animate it."""
    prompt = ui.arg_of(ev)[:PROMPT_MAX]
    if not prompt:
        return await ui.say(ev, ui.card('Usage', ['<code>.vid waves crashing on a lighthouse</code>',
                                                  'Or reply to a photo: <code>.vid she turns and smiles</code>']), 8)
    key = os.environ.get('FAL_KEY', '').strip()
    if not key:
        return await ui.say(ev, ui.card('Generation failed', ['fal.ai is not set. Add <code>FAL_KEY</code> in Render']), 12)

    async def make():
        source, size = None, (1920, 1080)
        if animating:
            if (getattr(getattr(reply, 'file', None), 'size', 0) or 0) > imagegen.SOURCE_MAX:
                raise VidError('That picture is too large to animate')
            raw = await reply.download_media(bytes)
            if not raw:
                raise VidError('Could not download that picture')
            source, *size = await asyncio.to_thread(prepare_source, raw)
        video = await request_video(key, prompt, source)
        made.update(video)
        return await asyncio.to_thread(download, video['url']), size

    made = {}   # filled once fal has made the clip, so its link is not lost if a later step fails
    tmp = None
    try:
        reply = await ev.get_reply_message()
        animating = imagegen._is_picture(reply)
        data, size = await ui.with_progress(ev, 'Generating video', make())
        tmp = tempfile.mkdtemp()
        path = os.path.join(tmp, 'video.mp4')
        with open(path, 'wb') as f:
            f.write(data)
        text, entities = imagegen._caption(prompt, 'Video Generated ⚡')
        await state.client.send_file(ev.chat_id, path, caption=text, formatting_entities=entities,
                                     attributes=_attributes(made, size), supports_streaming=True,
                                     reply_to=ev.reply_to_msg_id)
        await ev.delete()
    except Exception as e:
        log.warning('Video command failed', exc_info=True, extra={'task': '.vid'})
        lines = [html.escape(_reason(e)[:300], False)]
        if made:   # already paid for: keep the card up so the link can be opened
            lines.append(f'<a href="{html.escape(made["url"])}">Open the finished video</a>')
        await ui.say(ev, ui.card('Upload failed' if made else 'Generation failed', lines), 0 if made else 12)
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)


COMMANDS = [
    Command(('vid',), vid_cmd, '.vid prompt', 'make a short video with sound, or animate a replied photo',
            'AI and search', guide='.vid a red fox running in snow  ·  reply to a photo: .vid the camera zooms in'),
]
