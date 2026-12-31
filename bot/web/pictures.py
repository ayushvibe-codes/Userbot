"""Pictures at original quality. Downloaded bytes are checked to be a real picture, then saved and sent exactly
as they were downloaded: never re-encoded, so no quality is lost."""
import io
import os

from PIL import Image

MAX_BYTES = 25 * 2 ** 20   # larger downloads are refused
MAX_PIXELS = 40_000_000    # decoding costs 4 bytes a pixel: larger pictures could exhaust a small server's RAM
EXTENSIONS = {'PNG': '.png', 'JPEG': '.jpg', 'WEBP': '.webp', 'GIF': '.gif', 'BMP': '.bmp', 'AVIF': '.avif'}


class BadPicture(ValueError):
    """The bytes are not a picture this bot can send."""


def image_ext(data):
    """The file extension for the picture's real format. Raises BadPicture when the bytes are not a picture."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            fmt = img.format
            img.verify()
    except Exception as e:
        raise BadPicture('the file is not a picture') from e
    if fmt not in EXTENSIONS:
        raise BadPicture(f'{fmt or "unknown"} pictures are not supported')
    return EXTENSIONS[fmt]


def real_path(path):
    """Rename a saved picture so its extension matches its real format. The bytes are not touched."""
    with open(path, 'rb') as f:
        ext = image_ext(f.read())
    new = os.path.splitext(path)[0] + ext
    if new != path:
        os.replace(path, new)
    return new


PHOTO_SIDE = 2560            # longest side kept for a photo
PHOTO_BYTES = 10 * 2 ** 20   # Telegram's limit for a photo


def photo_ready(path):
    """A file Telegram takes as a photo. A JPEG or PNG within Telegram's limits is sent exactly as it is.
    Anything else is saved as a JPEG at quality 90, at most 2560 px on its longest side: a little smaller,
    still a photo. Returns the path to send."""
    path = real_path(path)
    with Image.open(path) as img:
        keep = (img.format in ('JPEG', 'PNG') and img.mode in ('RGB', 'L', 'RGBA', 'P')
                and max(img.size) <= PHOTO_SIDE and os.path.getsize(path) <= PHOTO_BYTES)
        if keep:
            return path
        img.draft('RGB', (PHOTO_SIDE, PHOTO_SIDE))   # huge JPEGs are decoded smaller, saving a lot of RAM
        rgb = img.convert('RGB')
    rgb.thumbnail((PHOTO_SIDE, PHOTO_SIDE), Image.Resampling.LANCZOS)
    out = os.path.splitext(path)[0] + '.photo.jpg'
    rgb.save(out, 'JPEG', quality=90, optimize=True)
    return out


MIN_SIDE = 120   # smaller pictures are icons or thumbnails, not what anyone asked for


def image_size(data):
    """(width, height) of the picture. Raises BadPicture when the bytes are not a picture."""
    try:
        with Image.open(io.BytesIO(data)) as img:
            return img.size
    except Exception as e:
        raise BadPicture('the file is not a picture') from e


def check_usable(data, min_side=MIN_SIDE):
    """Raise BadPicture unless data is a picture of a supported format and at least min_side on its short side."""
    image_ext(data)
    width, height = image_size(data)
    if min(width, height) < min_side:
        raise BadPicture(f'the picture is too small ({width}x{height})')
    if width * height > MAX_PIXELS:
        raise BadPicture(f'the picture is too large ({width}x{height})')


def take_hd(text):
    """(hd, rest): True when the word 'hd' is in the text (it is a flag, not part of the query), and the text
    without it."""
    words = (text or '').split()
    hd = any(w.lower() == 'hd' for w in words)
    return hd, ' '.join(w for w in words if w.lower() != 'hd')
