"""Downloading, checking and scoring pictures."""
import logging
import re
import urllib.error
import urllib.parse

from bot.web import net, pictures, scrape

log = logging.getLogger(__name__)


STOPWORDS = {'a', 'an', 'the', 'of', 'in', 'on', 'at', 'to', 'for', 'and', 'or', 'with', 'by', 'from', 'is', 'are'}


MIN_THUMB_SIDE = 48        # allow thumbnails when full-res fails


def _origin_of(url):
    parts = urllib.parse.urlsplit(url or '')
    return f'{parts.scheme}://{parts.netloc}/' if parts.scheme and parts.netloc else ''


def _verify_bytes(data, is_thumb=False):
    """Validate downloaded bytes by actually opening with Pillow (ignores lying Content-Type headers)."""
    if not data:
        raise pictures.BadPicture('empty image response')
    if len(data) > pictures.MAX_BYTES:
        raise pictures.BadPicture('the picture is too large')
    min_side = MIN_THUMB_SIDE if is_thumb else 80
    pictures.check_usable(data, min_side=min_side)


def _fetch_raw(url, referer=None, timeout=6):
    """Download image bytes with browser headers, accepting any non-HTML binary response."""
    img_origin = _origin_of(url)
    page_origin = _origin_of(referer) if referer else ''
    header_tries = []
    if page_origin:
        header_tries.append({'Referer': page_origin})
    if img_origin and img_origin != page_origin:
        header_tries.append({'Referer': img_origin})
    header_tries.append({})

    last_err = None
    for hdrs in header_tries:
        try:
            data = net.fetch_image(url, headers=hdrs, timeout=timeout, strict_type=False, max_bytes=pictures.MAX_BYTES + 1)
            if data:
                return data
        except urllib.error.HTTPError as e:
            last_err = e
            if e.code not in (401, 403):     # a missing or failing file: another Referer will not help
                break
        except OSError as e:                  # timed out or unreachable: trying again only adds delay
            last_err = e
            break
        except Exception as e:                # e.g. an HTML "hotlinking is not allowed" page
            last_err = e
    raise last_err or pictures.BadPicture('could not download image')


def save_image(url, dest, referer=None, is_thumb=False):
    """Download & validate an image URL and write raw bytes to dest without re-encoding."""
    data = _fetch_raw(url, referer=referer, timeout=5 if is_thumb else 6)
    _verify_bytes(data, is_thumb=is_thumb)
    with open(dest, 'wb') as f:
        f.write(data)


def save_first_ok(urls, dest, referer=None):
    """Try full-resolution URL(s) first; if they fail or are blocked, automatically fall back to thumbnail URL(s)."""
    if scrape.is_blocked_url(referer):
        return False
    clean_urls = [u for u in urls if u and not scrape.is_blocked_url(u)]
    for idx, url in enumerate(clean_urls):
        is_thumb = idx > 0
        try:
            save_image(url, dest, referer=referer, is_thumb=is_thumb)
            return True
        except Exception:
            log.debug('Image URL failed (%s), trying next fallback', url[:80])
    return False


def _words(text):
    out = set()
    for w in re.findall(r'\w+', (text or '').lower()):
        if w in STOPWORDS or len(w) < 2:
            continue
        if len(w) > 4 and w.endswith('ies'):
            w = w[:-3] + 'y'
        elif len(w) > 3 and w.endswith('es'):
            w = w[:-2]
        elif len(w) > 3 and w.endswith('s') and not w.endswith('ss'):
            w = w[:-1]
        out.add(w)
    return out


def match_score(query, *fields):
    """Score hit relevance strictly against the query with exact-phrase boost and zero-overlap penalty."""
    text = ' '.join(f for f in fields if f)
    title = fields[0] if fields else ''
    q_norm = ' '.join(re.findall(r'\w+', (query or '').lower()))
    t_norm = ' '.join(re.findall(r'\w+', (title or '').lower()))
    if t_norm and q_norm and t_norm == q_norm:
        return 1.0
    hit_words, query_words = _words(text), _words(query)
    if not query_words:
        return 0.5
    if not hit_words:
        return 0.15
    overlap = len(query_words & hit_words) / len(query_words)
    phrase = 0.18 if len(q_norm) >= 4 and q_norm in ' '.join(re.findall(r'\w+', text.lower())) else 0.0
    if overlap == 0:
        return 0.12
    return round(min(0.98, 0.25 + 0.65 * overlap + phrase), 2)


def _unpack_candidate(c):
    if len(c) >= 5:
        return c[0], c[1], c[2], c[3], c[4]
    return c[0], c[1], c[2], c[3], ''


def save_best(candidates, dest):
    for cand in candidates:   # the caller's order is the priority
        score, title, credit, urls, page_url = _unpack_candidate(cand)
        if save_first_ok(urls, dest, referer=_origin_of(page_url) or None):
            return title, credit, score, page_url
    return None
