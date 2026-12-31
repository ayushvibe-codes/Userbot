"""Emoji for quotes: custom emoji in quoted messages by ID from Telegram, and standard emoji artwork (Apple, then Twemoji) cached on disk. Misses are retried after 7 days."""
import os
import io
import logging
import time
from functools import lru_cache
from PIL import Image
from telethon.tl import functions
from bot.web import net
from bot.core import settings, state


CE = {}              # custom emoji id -> image, already at quote size (see emoji_image)
CE_LIMIT = 1024      # oldest entries are dropped beyond this, so a long-running bot cannot grow without bound


async def fetch_custom(ids):
    ids = [i for i in set(ids) if i not in CE]
    if not ids:
        return
    try:
        docs = await state.client(functions.messages.GetCustomEmojiDocumentsRequest(document_id=ids))
    except Exception:
        return
    for dc in docs:
        try:
            thumb = None if dc.mime_type == 'image/webp' else -1
            data = await state.client.download_media(dc, file=bytes, thumb=thumb)
            # Resize once here, to the size quotes draw at: the stored image is small and needs no resize per use
            CE[dc.id] = Image.open(io.BytesIO(data)).convert('RGBA').resize((settings.EW, settings.EW), Image.LANCZOS)
            while len(CE) > CE_LIMIT:
                CE.pop(next(iter(CE)))
        except Exception:
            pass


def emoji_path(e):
    full = '-'.join(f'{ord(x):x}' for x in e)
    return f'{settings.ED}/{full}.png'


def fetch_emoji(e):
    dest = emoji_path(e)
    marker = dest + '.none'
    if os.path.exists(dest):
        return
    if os.path.exists(marker) and time.time() - os.path.getmtime(marker) < 7 * 86400:
        return
    full = [f'{ord(x):x}' for x in e]
    bare = [x for x in full if x != 'fe0f']
    names = list(dict.fromkeys(['-'.join(full), '-'.join(bare), '-'.join(bare + ['fe0f'])]))
    urls = [f'https://cdn.jsdelivr.net/npm/emoji-datasource-apple@15.0.1/img/apple/64/{n}.png' for n in names]
    urls += [f'https://cdn.jsdelivr.net/gh/jdecked/twemoji@15.1.0/assets/72x72/{n}.png' for n in names]
    # Most candidate names 404 by design, so misses are DEBUG; only the final miss is reported.
    if not any(net.fetch_url(u, dest, level=logging.DEBUG) for u in urls):
        logging.getLogger(__name__).info('No emoji image found for %s; retrying in 7 days', e)
        with open(marker, 'w', encoding='utf-8'):
            pass


@lru_cache(maxsize=512)   # each entry is one small RGBA image (about 11 KB), so this stays a few MB
def emoji_file(path):
    return Image.open(path).convert('RGBA').resize((settings.EW, settings.EW), Image.LANCZOS)


def emoji_image(kind, val):
    try:
        if kind == 'c':
            return CE.get(val)
        return emoji_file(emoji_path(val))
    except Exception:
        return None
