"""Turns media into Telegram stickers: WEBP for still pictures, VP9 WEBM for moving ones.

A sticker is always 512 px on its long side. Still pictures are converted in memory; only FFmpeg input and
output use a temporary folder, which is removed as soon as the sticker's bytes have been read.
"""
import asyncio
import io
import json
import os
import tempfile
from dataclasses import dataclass

from PIL import Image, ImageOps

from bot.core import state
from bot.quotes import webm

SIDE = 512
STATIC_LIMIT = 512_000
ALPHA_CODECS = ('gif', 'apng', 'png', 'webp', 'qtrle')


@dataclass(frozen=True)
class Sticker:
    """A finished sticker, held in memory so it can be sent and later added to a pack."""
    data: bytes
    width: int
    height: int
    video: bool = False

    @property
    def mime(self):
        return 'video/webm' if self.video else 'image/webp'

    def file(self):
        """A fresh file object. Telegram reads the type from its name."""
        f = io.BytesIO(self.data)
        f.name = 'sticker.webm' if self.video else 'sticker.webp'
        return f


def fit(w, h, even=False):
    """(w, h) scaled so that the long side is exactly 512. Video needs even sides."""
    k = SIDE / max(w, h)
    if even:
        return tuple(max(2, round(v * k / 2) * 2) for v in (w, h))
    return tuple(max(1, round(v * k)) for v in (w, h))


def encode_webp(canvas):
    """The best WebP quality that fits Telegram's 512 KB sticker limit."""
    for quality in (95, 85, 70, 50):
        out = io.BytesIO()
        canvas.save(out, 'WEBP', quality=quality)
        if out.tell() <= STATIC_LIMIT:
            return Sticker(out.getvalue(), *canvas.size)
    raise ValueError('The picture is too detailed for a sticker')


def still_sticker(data, overlay=None):
    """A static sticker from image bytes. `overlay(width, height)` returns an RGBA layer to draw on top."""
    with Image.open(io.BytesIO(data)) as source:
        source.draft('RGB', (SIDE, SIDE))   # big JPEGs decode at a fraction of the size
        im = ImageOps.exif_transpose(source).convert('RGBA')
    size = fit(*im.size)
    if size != im.size:
        im = im.resize(size, Image.Resampling.LANCZOS)
    if overlay:
        im.alpha_composite(overlay(*size))
    return encode_webp(im)


async def probe(path):
    """(width, height, codec, frames per second, has transparency) of the first video stream."""
    proc = await asyncio.create_subprocess_exec(
        'ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
        'stream=width,height,codec_name,pix_fmt,avg_frame_rate:stream_tags=alpha_mode:stream_side_data=rotation',
        '-of', 'json', path, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        out, _ = await asyncio.wait_for(proc.communicate(), 15)
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    try:
        stream = json.loads(out)['streams'][0]
        w, h = int(stream['width']), int(stream['height'])
    except (ValueError, KeyError, IndexError):
        raise ValueError('Could not read the video') from None
    if any(abs(int(d.get('rotation', 0))) % 180 == 90 for d in stream.get('side_data_list', [])):
        w, h = h, w   # FFmpeg rotates phone videos while decoding
    num, _, den = str(stream.get('avg_frame_rate', '0/1')).partition('/')
    fps = float(num) / float(den) if float(den or 0) else 0
    codec, pix = stream.get('codec_name', ''), stream.get('pix_fmt', '')
    tags = {k.lower(): v for k, v in stream.get('tags', {}).items()}
    alpha = (codec in ALPHA_CODECS or tags.get('alpha_mode') == '1'
             or pix.startswith(('yuva', 'rgba', 'bgra', 'argb', 'abgr')))
    return w, h, codec, fps, alpha


async def video_sticker(src, folder, overlay=None):
    """A video sticker (VP9 WEBM, at most 2.9 s, 30 fps, 256 KB, no sound) from a GIF, video or WEBM file."""
    w, h, codec, fps, alpha = await probe(src)
    width, height = fit(w, h, even=True)
    # only libvpx reads the transparency of a VP9 sticker; other codecs use FFmpeg's own decoder
    inputs = (['-c:v', 'libvpx-vp9'] if codec == 'vp9' else []) + ['-t', webm.MAX_SECONDS, '-i', src]
    chain = f'[0:v]scale={width}:{height},setsar=1' + (',fps=30' if fps > 30.5 else '')
    if overlay:
        layer = os.path.join(folder, 'overlay.png')
        await asyncio.to_thread(lambda: overlay(width, height).save(layer, compress_level=1))
        inputs += ['-i', layer]
        chain += '[bg];[bg][1:v]overlay=0:0:format=auto'
    out = os.path.join(folder, 'sticker.webm')
    if not await webm.encode_sticker(inputs, chain + '[out]', 'out', out, 'yuva420p' if alpha else 'yuv420p'):
        raise ValueError('Could not encode a video sticker under 256 KB')
    with open(out, 'rb') as f:
        return Sticker(f.read(), width, height, video=True)


def classify(msg):
    """'static_sticker', 'video_sticker', 'still', 'motion', or None when it cannot become a sticker."""
    if msg is None or not msg.media:
        return None
    if msg.photo:
        return 'still'
    if msg.sticker:
        mime = (getattr(msg.file, 'mime_type', '') or '').lower()
        if mime == 'application/x-tgsticker':
            return None
        return 'video_sticker' if mime == 'video/webm' else 'static_sticker'
    if msg.gif or msg.video:
        return 'motion'
    if msg.document:
        mime = (msg.document.mime_type or '').split(';', 1)[0].strip().lower()
        if mime == 'image/gif' or mime.startswith('video/'):
            return 'motion'
        if mime.startswith('image/'):
            return 'still'
    return None


async def _download_bytes(msg):
    data = await state.client.download_media(msg, file=bytes)
    if not data:
        raise ValueError('Could not download the replied media')
    return data


async def from_message(msg, overlay=None):
    """The sticker for a message's media. A sticker that needs no drawing is reused without re-encoding."""
    kind = classify(msg)
    if kind is None:
        raise ValueError('This media cannot become a sticker')
    if kind == 'video_sticker' and not overlay:
        w, h = getattr(msg.file, 'width', None) or SIDE, getattr(msg.file, 'height', None) or SIDE
        return Sticker(await _download_bytes(msg), w, h, video=True)
    if kind in ('still', 'static_sticker'):
        data = await _download_bytes(msg)
        if kind == 'static_sticker' and not overlay:
            with Image.open(io.BytesIO(data)) as im:
                if im.format == 'WEBP' and max(im.size) == SIDE and len(data) <= STATIC_LIMIT:
                    return Sticker(data, *im.size)
        return await asyncio.to_thread(still_sticker, data, overlay)
    with tempfile.TemporaryDirectory() as folder:
        src = await state.client.download_media(msg, os.path.join(folder, 'in'))
        if not src:
            raise ValueError('Could not download the replied media')
        return await video_sticker(src, folder, overlay)
