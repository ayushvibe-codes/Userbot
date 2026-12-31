"""Fast, unrestricted multi-engine web image search with thumbnail fallbacks.

Runs scraping engines with tight timeouts so `.img` stays snappy:
- `ddgs` Python library (`from ddgs import DDGS`, `ddgs.images(...)`)
- `bing` direct HTML image scraper
- `ddg` direct DuckDuckGo HTML / i.js scraper
- `google` Programmable Search (when GOOGLE_CSE_KEY & GOOGLE_CSE_CX are set)

Every hit yields original URL first and thumbnail URL second so failed full-res downloads
seamlessly fall back to the thumbnail without dropping the result.
"""
import html
import json
import logging
import re
import time
import urllib.parse
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from bot.core import links as _links
from bot.web import net

log = logging.getLogger(__name__)

UA = {'User-Agent': net.BROWSER_UA}
MAX_RESULTS = 60


def _host(url):
    return (urllib.parse.urlsplit(url or '').hostname or '').removeprefix('www.')


def _usable(url):
    if not url or not isinstance(url, str):
        return False
    low = url.strip().lower()
    if low.startswith('//'):
        return True
    return low.startswith(('http://', 'https://')) and not low.split('?', 1)[0].endswith(('.svg', '.ico'))


def _norm_url(url):
    u = (url or '').strip()
    if u.startswith('//'):
        return 'https:' + u
    return u


def bing_results(query, limit=MAX_RESULTS):
    """Direct Bing Images HTML scraper — fast, keyless, rich thumbnails."""
    def read(first):
        try:
            return net.web_get('https://www.bing.com/images/search?' + urllib.parse.urlencode(
                {'q': query[:200], 'form': 'HDRSC2', 'first': first, 'adlt': 'off'}), timeout=7).decode('utf-8', 'ignore')
        except Exception:
            if first == 1:
                raise
            return ''

    with ThreadPoolExecutor(max_workers=2) as pool:   # two pages at once
        page = ''.join(pool.map(read, (1, 36)))
    out = []
    for raw in re.findall(r'class="iusc"[^>]*?\sm="([^"]+)"', page)[:limit]:
        try:
            meta = json.loads(html.unescape(raw))
        except ValueError:
            continue
        out.append({
            'title': meta.get('t', ''),
            'url': _norm_url(meta.get('murl', '')),
            'thumb': _norm_url(meta.get('turl', '')),
            'width': None,
            'height': None,
            'page': _norm_url(meta.get('purl', '')),
        })
    return out


def duckduckgo_results(query, limit=MAX_RESULTS):
    """Direct DuckDuckGo vqd + i.js image scraper."""
    page = net.web_get(
        'https://duckduckgo.com/?' + urllib.parse.urlencode({'q': query[:200], 'iax': 'images', 'ia': 'images', 'kp': '-2'}),
        timeout=6,
    ).decode('utf-8', 'ignore')
    token = re.search(r'vqd=["\']?([\d-]+)', page)
    if not token:
        return []
    data = net.fetch_json(
        'https://duckduckgo.com/i.js?' + urllib.parse.urlencode({
            'l': 'us-en', 'o': 'json', 'q': query[:200], 'vqd': token[1], 'f': ',,,,,', 'p': '-1',
        }),
        headers={'Referer': 'https://duckduckgo.com/', 'X-Requested-With': 'XMLHttpRequest', **UA},
        timeout=7,
    )
    return [{
        'title': r.get('title', ''),
        'url': _norm_url(r.get('image', '')),
        'thumb': _norm_url(r.get('thumbnail', '')),
        'width': r.get('width'),
        'height': r.get('height'),
        'page': _norm_url(r.get('url', '')),
    } for r in (data.get('results') or [])[:limit]]


ENGINES = (
    ('Bing', bing_results),
    ('DuckDuckGo', duckduckgo_results),
)

_IMG_STOP = {'a', 'an', 'the', 'of', 'in', 'on', 'at', 'to', 'for', 'and', 'or', 'with', 'by', 'from', 'is', 'are',
              'image', 'images', 'photo', 'photos', 'pic', 'pics', 'picture', 'pictures', 'hd', '4k', 'wallpaper'}
_BAD_IMG_URL = re.compile(
    r'facebook_share|fb_share|default_open_graph|og[-_]image|twitter[-_]card|share[-_]image|social[-_]share|'
    r'placeholder|no[-_]?image|spacer|tracking|pixel|favicon|'
    r'sprite|avatar|badge|blank\.(?:gif|png|jpg)|gravatar\.com',
    re.I,
)


def _int_or_zero(value):
    try:
        return int(value) if value else 0
    except (TypeError, ValueError):
        return 0


def _stem(word):
    w = word.lower()
    if len(w) > 4 and w.endswith('ies'):
        return w[:-3] + 'y'
    if len(w) > 3 and w.endswith('es'):
        return w[:-2]
    if len(w) > 3 and w.endswith('s') and not w.endswith('ss'):
        return w[:-1]
    return w


def _img_tokens(text):
    return {_stem(w) for w in re.findall(r'\w+', (text or '').lower())
            if len(w) >= 2 and w not in _IMG_STOP}


def is_junk_image_url(url):
    return bool(_BAD_IMG_URL.search(url or ''))


def _squash(text):
    """Lower case with spaces and punctuation removed, so "Shin-chan", "Shin Chan" and "shinchan" are one word."""
    return ''.join(re.findall(r'[^\W_]+', (text or '').lower()))


def on_topic(query, title, *urls):
    """True when the picture's title or address really mentions what was asked for. At least half of the query's
    words must appear (all of one or two). Queries in other scripts cannot be judged this way and are let through."""
    words = _img_tokens(query)
    if not words or not query.isascii():
        return True
    text = ' '.join([title or ''] + [urllib.parse.unquote(urllib.parse.urlsplit(u or '').path) for u in urls])
    tokens = _img_tokens(text.replace('_', ' ').replace('-', ' '))
    packed = _squash(text)
    hits = sum(1 for w in words if w in tokens or (len(w) >= 4 and w in packed))
    whole = _squash(query)
    if len(whole) >= 5 and whole in packed:
        return True
    need = len(words) if len(words) <= 2 else (len(words) + 1) // 2
    return hits >= need


def relevance_score(query, title, orig_url='', page_url='', rank=0, width=0, height=0):
    """Score image match strictly against the query rather than trusting raw engine rank."""
    q_tokens = _img_tokens(query)
    if not q_tokens:
        return round(max(0.35, 0.78 - 0.02 * rank), 3)

    t_tokens = _img_tokens(title)
    url_path = urllib.parse.unquote(urllib.parse.urlsplit(orig_url).path + ' ' + urllib.parse.urlsplit(page_url).path)
    u_tokens = _img_tokens(url_path.replace('-', ' ').replace('_', ' '))

    title_hit = len(q_tokens & t_tokens) / len(q_tokens)
    url_hit = len(q_tokens & u_tokens) / len(q_tokens)
    # Weight title match heavily, fall back gracefully to URL slug match
    combined = max(title_hit, 0.72 * title_hit + 0.55 * url_hit)
    joined = len(_squash(query)) >= 5 and _squash(query) in _squash(f'{title} {url_path}')
    if joined:
        combined = max(combined, 0.95)

    # Exact phrase boost
    q_clean = ' '.join(re.findall(r'\w+', (query or '').lower()))
    hay = ' '.join(re.findall(r'\w+', f'{title} {url_path}'.lower()))
    phrase_bonus = 0.22 if len(q_clean) >= 4 and q_clean in hay else 0.0

    # Resolution & aspect-ratio quality
    res_bonus = 0.0
    if width >= 1200 or height >= 1200:
        res_bonus = 0.10
    elif width >= 700 or height >= 700:
        res_bonus = 0.06
    elif 0 < width < 220 and 0 < height < 220:
        res_bonus = -0.25
    ratio_pen = 0.0
    if width > 0 and height > 0:
        ratio = max(width / height, height / width)
        if ratio > 4.2:
            ratio_pen = -0.22

    # Tiny rank tie-breaker (far smaller than actual relevance!)
    rank_bonus = max(0.0, 0.12 - 0.008 * rank)
    # Heavy penalty for zero token overlap when a query was given
    miss_pen = -0.35 if (title_hit == 0 and url_hit == 0 and not joined) else 0.0

    raw = 0.22 + 0.65 * combined + phrase_bonus + res_bonus + ratio_pen + rank_bonus + miss_pen
    return round(max(0.02, min(0.99, raw)), 3)


def _to_candidates(name, results, query):
    out = []
    for rank, r in enumerate(results):
        orig = _norm_url(r.get('url', ''))
        thumb = _norm_url(r.get('thumb', ''))
        if is_junk_image_url(orig):
            orig = ''
        if is_junk_image_url(thumb):
            thumb = ''
        raw_urls = []
        if orig and _usable(orig):
            raw_urls.append(orig)
        if thumb and _usable(thumb):
            raw_urls.append(thumb)
        seen_u = set()
        urls = [u for u in raw_urls if not (u in seen_u or seen_u.add(u))]
        if not urls:
            continue
        width = _int_or_zero(r.get('width'))
        height = _int_or_zero(r.get('height'))
        page_url = _norm_url(r.get('page', ''))
        if page_url and not page_url.lower().startswith(('http://', 'https://')):
            page_url = 'https://' + page_url
        real_title = (r.get('title') or '').strip()[:120]
        title = real_title or query
        score = relevance_score(query, real_title, orig or urls[0], page_url, rank, width, height)
        host = _host(page_url) or (r.get('source') or '').strip() or name
        clean_host = _links.source_name(page_url or host)
        credit = clean_host if name == 'DDGS' else f'{clean_host} · {name}'
        out.append((score, title, credit, urls, page_url or urls[0]))
    out.sort(key=lambda c: -c[0])
    return out


def engine_candidates(engine_name, query):
    """Run one specific web engine by name ('Bing', 'DuckDuckGo')."""
    fn = dict(ENGINES).get(engine_name)
    if fn is None:
        return []
    return _to_candidates(engine_name, fn(query), query)


ENGINE_SECONDS = 6       # how long the engines get
SLOW_SECONDS = 11        # how long they get when none has answered usefully yet
ENOUGH_RESULTS = 12      # with this many results, slower engines get only GRACE_SECONDS more
GRACE_SECONDS = 1.0


def host_candidates(host, words):
    """Search-engine pictures whose page is on `host`, for a site that refuses the bot itself."""
    host = host.lower().removeprefix('www.')

    def on_host(candidate):
        page_host = _host(candidate[4]).lower()
        return page_host == host or page_host.endswith('.' + host)

    for wording in (f'site:{host} {words}', f'{words} {host.split(".")[0]}'):
        found = [c for c in _web_round(wording, words) if on_host(c)]
        if found:
            return found
    return []


def _wait_engines(futures):
    """The engine searches that are worth waiting for: all of them, unless plenty of results are already in."""
    start = time.monotonic()
    deadline = start + ENGINE_SECONDS
    done, pending, results, hurried = set(), set(futures), 0, False
    while pending:
        left = deadline - time.monotonic()
        if left <= 0:
            if results or deadline >= start + SLOW_SECONDS:
                break
            deadline = start + SLOW_SECONDS      # nothing usable yet: give the slow engines longer
            continue
        finished, pending = wait(pending, timeout=left, return_when=FIRST_COMPLETED)
        for future in finished:
            done.add(future)
            if future.exception() is None:
                results += len(future.result() or [])
        if results >= ENOUGH_RESULTS and not hurried:
            hurried = True
            deadline = min(deadline, time.monotonic() + GRACE_SECONDS)
    return done


def _web_round(wording, query):
    """Race Bing and DuckDuckGo in parallel with relevance ranking and cross-engine consensus."""
    active = ENGINES
    collected = []
    pool = ThreadPoolExecutor(max_workers=len(active))
    futures = {pool.submit(fn, wording): (idx, n) for idx, (n, fn) in enumerate(active)}
    try:
        done = _wait_engines(futures)
        for fut in [f for f in futures if f in done]:
            idx, name = futures[fut]
            try:
                res = fut.result()
                if res:
                    collected.append((idx, name, _to_candidates(name, res, query)))
            except Exception:
                log.info('%s image engine failed', name)
    except Exception:
        pass
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    if not collected:
        return []
    collected.sort(key=lambda item: item[0])
    by_url, engines_seen = {}, {}
    for _, name, cands in collected:
        for c in cands:
            key = c[3][0]
            engines_seen.setdefault(key, set()).add(name)
            if key not in by_url or c[0] > by_url[key][0]:
                by_url[key] = c
    merged = []
    for key, (score, title, credit, urls, page_url) in by_url.items():
        # Cross-engine consensus boost when multiple independent engines pick the same image
        boost = 0.08 * (len(engines_seen[key]) - 1)
        merged.append((round(min(0.99, score + boost), 3), title, credit, urls, page_url))
    merged.sort(key=lambda c: -c[0])
    return merged
