"""Quote fonts, all installed in the Docker image by apt. Nothing is downloaded.

1. DejaVu Sans, Sans Mono (fonts-dejavu-core): Latin, Greek, Cyrillic, most symbols.
2. Noto (fonts-noto-core): fallback for scripts DejaVu lacks, such as Devanagari, Thai, Arabic.
   Chinese, Japanese and Korean come from fonts-noto-cjk.
A character no face can draw is first tried in its plain form (fullwidth letters), then left out,
and logged once so you can see which scripts need a font.
"""
import glob
import logging
import os
import threading
import unicodedata
from array import array
from bisect import bisect_left
from functools import lru_cache
from PIL import ImageFont
from fontTools.ttLib import TTFont
from bot.core import settings

log = logging.getLogger(__name__)
FOLDERS = ('/usr/share/fonts/truetype/dejavu', '/usr/share/fonts/dejavu', '/usr/share/fonts/TTF')
NOTO_FOLDERS = ('/usr/share/fonts/truetype/noto', '/usr/share/fonts/opentype/noto')
# Scripts that one face must draw on its own. Without this, DejaVu or an unrelated Noto face takes some
# letters of a word (Urdu, Tamil), which breaks letter joining.
SCRIPT_FACES = (
    (0x0600, 0x06FF, 'Arabic'), (0x0750, 0x077F, 'Arabic'), (0x08A0, 0x08FF, 'Arabic'),
    (0x0900, 0x097F, 'Devanagari'), (0x0980, 0x09FF, 'Bengali'), (0x0A00, 0x0A7F, 'Gurmukhi'),
    (0x0A80, 0x0AFF, 'Gujarati'), (0x0B00, 0x0B7F, 'Oriya'), (0x0B80, 0x0BFF, 'Tamil'),
    (0x0C00, 0x0C7F, 'Telugu'), (0x0C80, 0x0CFF, 'Kannada'), (0x0D00, 0x0D7F, 'Malayalam'),
)
BOXED = set()    # characters already logged as boxes
# Font objects are shared and not safe for concurrent drawing: quotes and charts take turns on this lock
DRAW_LOCK = threading.Lock()


def _find(name):
    for folder in FOLDERS:
        path = os.path.join(folder, name)
        if os.path.exists(path):
            return path
    return None


def face_name(st):
    """DejaVu file name for the style flags (bold, italic, mono). DejaVu names its italics 'Oblique'."""
    family = 'DejaVuSansMono' if st & settings.MONO else 'DejaVuSans'
    bold, ital = bool(st & settings.B), bool(st & settings.I)
    return family + ('', '-Bold', '-Oblique', '-BoldOblique')[bold + 2 * ital] + '.ttf'


@lru_cache(None)
def face(st=0):
    """Path of the DejaVu face for these style flags. Falls back to the regular face, or None.
    Cached: the font files do not change while the bot runs, and this is asked for every character."""
    return _find(face_name(st)) or _find(face_name(0))


@lru_cache(maxsize=64)
def font(path, size=settings.FS):
    """Pillow font for a path. A missing or unreadable DejaVu face gives Pillow's small built-in font, and a warning."""
    try:
        return ImageFont.truetype(path, size) if path else ImageFont.load_default(size)
    except OSError as e:
        log.warning('Font %s could not be opened (%s); using Pillow\'s small built-in font', path, e)
        return ImageFont.load_default(size)


def status():
    """One line for the startup log: which font files the quotes and charts will use."""
    main = face(0)
    if not main:
        return 'DejaVu NOT FOUND in ' + ', '.join(FOLDERS) + ': quotes use the small built-in font'
    cjk = any('CJK' in os.path.basename(p) for p in noto_regular_files())
    return (f'DejaVu {os.path.basename(main)}; Noto fallback faces: {len(noto_regular_files())}; '
            f'CJK: {"yes" if cjk else "no"}')


@lru_cache(None)
def cmap(path):
    """Sorted code points one face draws, in a compact array (a set of ints costs far more memory)."""
    if not path:
        return array('I')
    with TTFont(path, fontNumber=0, lazy=True) as f:
        return array('I', sorted(f.getBestCmap() or {}))


def has(path, c):
    if not path:
        return False
    codes = cmap(path)
    code = ord(c)
    i = bisect_left(codes, code)
    return i < len(codes) and codes[i] == code


def strong_rtl(c):
    return bool(c) and unicodedata.bidirectional(c) in ('R', 'AL')


def fake_bold(st, path):
    """Bold drawn by thickening the outline, only when the bold face is missing."""
    return bool(st & settings.B) and (path is None or 'Bold' not in os.path.basename(path))


@lru_cache(None)
def noto_regular_files():
    """Every Noto Sans Regular face in the fallback folders, in a fixed order."""
    found = []
    for folder in NOTO_FOLDERS:
        found += sorted(glob.glob(os.path.join(folder, 'NotoSans*-Regular.ttf')))
        found += sorted(glob.glob(os.path.join(folder, 'NotoSansCJK*-Regular.ttc')))   # Chinese, Japanese, Korean
    # Some scripts (Tibetan) only come as a Serif face: tried last
    for folder in NOTO_FOLDERS:
        found += [p for p in sorted(glob.glob(os.path.join(folder, 'NotoSerif*-Regular.ttf')))
                  if not os.path.exists(p.replace('NotoSerif', 'NotoSans'))]
    return tuple(found)


@lru_cache(None)
def script_face(c, st):
    """The Noto face for the script of c, or None."""
    for low, high, name in SCRIPT_FACES:
        if low <= ord(c) <= high:
            for folder in NOTO_FOLDERS:
                for weight in (('Bold', 'Regular') if st & settings.B else ('Regular',)):
                    path = os.path.join(folder, f'NotoSans{name}-{weight}.ttf')
                    if _exists(path) and has(path, c):
                        return path
    return None


def warm():
    """Read the fallback character maps now, so the first render does not pay for it. Run in a thread."""
    for path in noto_regular_files():
        cmap(path)
    return len(noto_regular_files())


def fallback_face(c, st):
    """First installed Noto face that draws c, in the bold or italic style when that face has c."""
    for regular in noto_regular_files():
        if st & settings.B:
            bold = regular.replace('-Regular', '-Bold')
            if _exists(bold) and has(bold, c):
                return bold
        if has(regular, c):
            return regular
    return None


@lru_cache(None)
def _exists(path):
    return os.path.exists(path)


def pick(c, st):
    """(character, style, font path) to draw c.

    Negative squared letters become bold letters. A character the face cannot draw is replaced
    by its compatibility form (NFKC), and failing that by a box."""
    for start in (0x1F150, 0x1F170):
        if start <= ord(c) < start + 26:
            c, st = chr(65 + ord(c) - start), st | settings.B
    own = script_face(c, st)
    if own:
        return c, st, own
    path = face(st)
    if path is None:
        # No DejaVu installed. Pillow's built-in font only has Latin letters, so it is used for those alone;
        # any other character comes from a Noto face that draws it, or is left out. Never a box.
        if ord(c) < 0x250:
            return c, st, None
        other = fallback_face(c, st)
        if other:
            return c, st, other
        return '', st, None
    if has(path, c):
        return c, st, path
    plain = unicodedata.normalize('NFKC', c)
    if len(plain) == 1 and has(path, plain):
        return plain, st, path
    other = fallback_face(c, st)
    if other:
        return c, st, other
    if c not in BOXED:
        BOXED.add(c)
        log.info('No installed font draws U+%04X %r, so it is left out', ord(c), c)
    return '', st, path   # skipped: a box looks worse than a missing symbol
