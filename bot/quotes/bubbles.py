"""Media for quotes: sender colours and avatars, stickers and GIFs, and the bubble shape."""
import os
import io
import logging
import time
import asyncio
import unicodedata
from PIL import Image
from PIL import ImageDraw
from telethon import types
from bot.quotes import fonts
from bot.core import settings, state, ui

log = logging.getLogger(__name__)


NC = [(255, 129, 111), (255, 181, 86), (188, 150, 255), (118, 214, 125), (98, 213, 222), (110, 175, 255), (255, 134, 178)]


async def sender_of(m):
    try:
        if m.fwd_from:
            if m.fwd_from.from_name:
                return None, m.fwd_from.from_name
            src = await m.forward.get_sender() or await m.forward.get_chat()
            if src:
                return src, ui.display_name(src)
        src = await m.get_sender()
        return src, ui.display_name(src)
    except Exception:
        return None, 'Unknown'


def color_of(s, name):
    return NC[(getattr(s, 'id', None) or sum(map(ord, name))) % len(NC)]


async def build_avatar(snd, name, col):
    im = None
    try:
        data = await state.client.download_profile_photo(snd, file=bytes) if snd else None
        if data:
            im = Image.open(io.BytesIO(data)).convert('RGBA').resize((settings.AV, settings.AV), Image.LANCZOS)
    except Exception:
        pass
    if im is None:
        im = Image.new('RGBA', (settings.AV, settings.AV), col)
        first = next((c for c in name if unicodedata.normalize('NFKC', c).isalnum()), '?')
        ch = unicodedata.normalize('NFKC', first)[0].upper()
        path = fonts.pick(ch, settings.B)[2]
        ImageDraw.Draw(im).text((settings.AV / 2, settings.AV / 2), ch, font=fonts.font(path), fill='white', anchor='mm')
    mask = Image.new('L', (settings.AV * 4, settings.AV * 4), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, settings.AV * 4 - 1, settings.AV * 4 - 1), fill=255)
    im.putalpha(mask.resize((settings.AV, settings.AV), Image.LANCZOS))
    return im


AVATAR_CACHE = {}


AVATAR_LIMIT = 64   # decoded pictures held in memory


async def avatar(snd, name, col):
    key = getattr(snd, 'id', None)
    cached = AVATAR_CACHE.get(key) if key else None
    if cached and time.time() - cached[0] < 3600:
        return cached[1]
    im = await build_avatar(snd, name, col)
    if key:
        AVATAR_CACHE[key] = (time.time(), im)
        while len(AVATAR_CACHE) > AVATAR_LIMIT:
            AVATAR_CACHE.pop(next(iter(AVATAR_CACHE)))   # drop the oldest entry
    return im


def tgs_to_gif(src, dst):
    try:
        from rlottie_python import LottieAnimation
        LottieAnimation.from_tgs(src).save_animation(dst)
        return dst
    except Exception:
        return None


def decode(data):
    """Picture bytes -> RGBA image. Run in a thread: a large photo takes long enough to stall the bot."""
    return Image.open(io.BytesIO(data)).convert('RGBA')


async def media(m, tmp):
    try:
        if m.photo:
            return await asyncio.to_thread(decode, await m.download_media(bytes)), None
        d = m.document
        if not d:
            return None, None
        visual = m.sticker or m.gif or m.video or m.video_note or (d.mime_type or '').startswith('image/')
        if not visual:
            return None, None
        if (d.mime_type or '').startswith('image/') and d.size <= 10 * 2 ** 20:
            return await asyncio.to_thread(decode, await m.download_media(bytes)), None
        thumb = None
        try:
            data = await state.client.download_media(m, file=bytes, thumb=-1)
            if data:
                thumb = await asyncio.to_thread(decode, data)
        except Exception:
            pass
        video = None
        if d.size <= 20 * 2 ** 20:
            video = await state.client.download_media(m, file=os.path.join(tmp, f'v{m.id}'))
        if video and d.mime_type == 'application/x-tgsticker':
            video = await asyncio.to_thread(tgs_to_gif, video, os.path.join(tmp, f't{m.id}.gif'))
        if thumb is None:
            for a in d.attributes:
                if isinstance(a, (types.DocumentAttributeVideo, types.DocumentAttributeImageSize)):
                    thumb = Image.new('RGBA', (a.w, a.h), (60, 60, 60, 255))
        if video and m.sticker and thumb:
            thumb = Image.new('RGBA', thumb.size, (0, 0, 0, 0))
        return thumb, video
    except Exception:
        log.warning("Media could not be read, drawing the message without it", exc_info=True)
        return None, None


def bubble(size, colors):
    w, h = size
    if len(colors) == 1:
        fill = Image.new('RGBA', size, colors[0] + (255,))
    else:
        ramp = Image.linear_gradient('L').resize(size)
        fill = Image.composite(Image.new('RGBA', size, colors[1] + (255,)), Image.new('RGBA', size, colors[0] + (255,)), ramp)
    mask = Image.new('L', (w * 2, h * 2), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * 2 - 1, h * 2 - 1), radius=36 * settings.S, fill=255)
    fill.putalpha(mask.resize(size, Image.LANCZOS))
    return fill


def media_label(m):
    for attr, label in (('photo', '📷 Photo'), ('sticker', 'Sticker'), ('gif', 'GIF'), ('voice', '🎤 Voice message'),
                        ('audio', '🎵 Audio'), ('video_note', '📹 Video message'), ('video', '📹 Video'),
                        ('poll', '📊 Poll'), ('contact', '👤 Contact'), ('geo', '📍 Location')):
        if getattr(m, attr, None):
            return label
    if m.document:
        return '📄 ' + ((m.file.name if m.file else None) or 'File')
    return ''
