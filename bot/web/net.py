"""Web helpers shared by search, images, and emoji downloads."""
import asyncio
import logging
import os
import re
import html
import json
import urllib.parse
from datetime import datetime
from email.utils import parsedate_to_datetime
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor, wait
from urllib.error import HTTPError

from bot.web import health

log = logging.getLogger(__name__)


BROWSER_UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/131.0.0.0 Safari/537.36'
)

DEFAULT_AGE_COOKIES = {
    'age_verified': '1',
    'accessAgeDisclaimerPH': '1',
    'hasVisited': '1',
}
DEFAULT_COOKIE_HEADER = '; '.join(f'{k}={v}' for k, v in DEFAULT_AGE_COOKIES.items())

RETRY_STATUSES = (403, 429, 451, 503)
_BOT_CHALLENGE_RE = re.compile(
    r'(?i)(?:cf-browser-verification|cf_chl_opt|just a moment\.\.\.|'
    r'attention required!\s*\|\s*cloudflare|enable javascript and cookies|'
    r'checking your browser|ddos-guard|captcha-delivery|'
    r'age[-_ ]?(?:verification|gate|disclaimer))'
)


def origin_of(url):
    """Return 'scheme://host/' for url, or '' when invalid."""
    parts = urllib.parse.urlsplit(url or '')
    return f'{parts.scheme}://{parts.netloc}/' if parts.scheme and parts.netloc else ''


def browser_headers(url, headers=None, accept=None):
    """Realistic Chrome headers with dynamic Referer matching the target host and age-gate cookies."""
    origin = origin_of(url)
    req_headers = {
        'User-Agent': BROWSER_UA,
        'Accept': accept or 'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.9',
        'Cookie': DEFAULT_COOKIE_HEADER,
    }
    if origin:
        req_headers['Referer'] = origin
    if headers:
        for k, v in headers.items():
            if k.lower() == 'cookie' and v:
                req_headers['Cookie'] = f'{DEFAULT_COOKIE_HEADER}; {v}'
            else:
                req_headers[k] = v
    return req_headers


def is_bot_challenge(body):
    """True when response bytes/text look like a Cloudflare, anti-bot, or age-gate interstitial."""
    if not body:
        return False
    if isinstance(body, (bytes, bytearray)):
        if len(body) > 200_000:
            return False
        text = body[:40_000].decode('utf-8', 'ignore')
    else:
        if len(body) > 200_000:
            return False
        text = body[:40_000]
    return bool(_BOT_CHALLENGE_RE.search(text))


async def cffi_get_async(url, headers=None, timeout=15, cookies=None, max_bytes=None):
    """Fetch a URL using curl_cffi AsyncSession impersonating Chrome with age-gate cookies.
    Returns (bytes, headers_dict, final_url, status_code)."""
    req_headers = browser_headers(url, headers)
    # curl_cffi manages Cookie header better when passed via cookies=, avoid duplication if present
    req_headers.pop('Cookie', None)
    jar = {**DEFAULT_AGE_COOKIES, **(cookies or {})}
    from curl_cffi.requests import AsyncSession   # loaded on first use to keep startup light
    async with AsyncSession(impersonate='chrome') as session:
        resp = await session.get(url, headers=req_headers, cookies=jar, timeout=timeout, allow_redirects=True)
        status = int(resp.status_code)
        resp_headers = {k: v for k, v in (resp.headers or {}).items()}
        final_url = str(resp.url or url)
        data = resp.content or b''
        if max_bytes and len(data) > max_bytes:
            data = data[:max_bytes]
        if status >= 400:
            raise HTTPError(final_url, status, f'HTTP {status}', resp_headers, None)
        return data, resp_headers, final_url, status


def cffi_get(url, headers=None, timeout=15, cookies=None, max_bytes=None):
    """Synchronous wrapper around cffi_get_async for threaded search/scrape helpers."""
    coro = cffi_get_async(url, headers=headers, timeout=timeout, cookies=cookies, max_bytes=max_bytes)
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)
    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(asyncio.run, coro).result(timeout=timeout + 5)


def _download(url, level=logging.WARNING):
    """Return the response body, or None. A failure is logged with its HTTP status or exception."""
    try:
        req = urllib.request.Request(url, headers=browser_headers(url))
        with urllib.request.urlopen(req, timeout=15) as r:
            data = r.read()
        if is_bot_challenge(data):
            data, _, _, _ = cffi_get(url, timeout=15)
        return data
    except HTTPError as e:
        if e.code in RETRY_STATUSES:
            try:
                data, _, _, _ = cffi_get(url, timeout=15)
                return data
            except Exception as ce:
                log.log(level, 'Download curl_cffi fallback failed for %s: %s: %s', url, type(ce).__name__, ce)
        log.log(level, 'Download failed: %s returned HTTP %s %s', url, e.code, e.reason)
    except Exception as e:
        log.log(level, 'Download failed: %s: %s: %s', url, type(e).__name__, e)
    return None


def fetch_url(url, dest, level=logging.WARNING):
    """Save a URL to dest. Returns True on success. Failures are logged, never raised."""
    data = _download(url, level)
    if data is None:
        return False
    tmp = f'{dest}.{uuid.uuid4().hex}.part'   # unique per call: concurrent fetches of one file cannot clash
    try:
        with open(tmp, 'wb') as f:
            f.write(data)
        os.replace(tmp, dest)
        return True
    except OSError as e:
        log.warning('Could not write %s: %s', dest, e)
        try:
            os.remove(tmp)
        except OSError:
            pass
        return False


def web_get(url, headers=None, timeout=15):
    req_headers = browser_headers(url, headers)
    req = urllib.request.Request(url, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:   # closed even when the read fails
            data = r.read()
    except HTTPError as e:
        if e.code in RETRY_STATUSES:
            try:
                data, _, _, _ = cffi_get(url, headers=req_headers, timeout=timeout)
                return data
            except Exception:
                log.debug('curl_cffi fallback failed for %s after HTTP %s', url, e.code)
        raise
    if is_bot_challenge(data):
        try:
            cffi_data, _, _, _ = cffi_get(url, headers=req_headers, timeout=timeout)
            if cffi_data:
                return cffi_data
        except Exception:
            log.debug('curl_cffi challenge bypass failed for %s', url)
    return data


def _check_image_ctype(ctype, strict_type):
    clean = (ctype or '').split(';', 1)[0].strip().lower()
    if strict_type and clean and not clean.startswith('image/'):
        raise ValueError(f'unexpected Content-Type {clean} (expected image/*)')
    if not strict_type and clean in ('text/html', 'application/xhtml+xml', 'application/javascript', 'text/plain'):
        raise ValueError(f'HTML/text block ({clean})')


def fetch_image(url, headers=None, timeout=10, strict_type=True, max_bytes=None):
    """Download an image with realistic browser headers and curl_cffi TLS bypass on 403/503/blocks.
    When strict_type=False, skips rejecting servers with missing or generic Content-Type headers so
    Pillow can verify real bytes instead."""
    req_headers = browser_headers(
        url, headers=headers, accept='image/avif,image/webp,image/apng,image/*,*/*;q=0.8'
    )
    req = urllib.request.Request(url, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            _check_image_ctype(r.headers.get('Content-Type'), strict_type)
            return r.read(max_bytes) if max_bytes else r.read()
    except HTTPError as e:
        if e.code in RETRY_STATUSES:
            data, resp_headers, _, _ = cffi_get(url, headers=req_headers, timeout=timeout, max_bytes=max_bytes)
            ctype = next((v for k, v in resp_headers.items() if k.lower() == 'content-type'), '')
            _check_image_ctype(ctype, strict_type)
            return data
        raise
    except ValueError:
        data, resp_headers, _, _ = cffi_get(url, headers=req_headers, timeout=timeout, max_bytes=max_bytes)
        ctype = next((v for k, v in resp_headers.items() if k.lower() == 'content-type'), '')
        _check_image_ctype(ctype, strict_type)
        return data


def fetch_json(url, headers=None, timeout=8, body=None):
    req_headers = browser_headers(url, headers={'Accept': 'application/json,*/*;q=0.8', **(headers or {})})
    req = urllib.request.Request(url, data=body, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except HTTPError as e:
        if body is None and e.code in RETRY_STATUSES:
            data, _, _, _ = cffi_get(url, headers=req_headers, timeout=timeout)
            return json.loads(data)
        raise


def ddgs_text_results(query, limit=6):
    """Live web text search via `ddgs` Python library for fresher internet coverage."""
    from ddgs import DDGS

    with DDGS() as ddgs:
        raw = ddgs.text(query[:250], max_results=limit, safesearch='off') or []
    out = []
    for r in raw:
        if not isinstance(r, dict):
            continue
        url = (r.get('href') or r.get('url') or '').strip()
        if not url.startswith(('http://', 'https://')):
            continue
        out.append((clean_text(r.get('title', '')), url, clean_text(r.get('body', ''))))
    return out


def ddg_results(query):
    page = web_get('https://html.duckduckgo.com/html/?' + urllib.parse.urlencode({'q': query, 'kp': '-2'}), timeout=7).decode('utf-8', 'ignore')
    clean = lambda t: html.unescape(re.sub(r'<[^>]+>', '', t)).strip()
    results = []
    for block in page.split('class="result__a"')[1:]:
        link = re.search(r'href="([^"]+)"[^>]*>(.*?)</a>', block, re.S)
        if not link:
            continue
        url = html.unescape(link[1])
        real = urllib.parse.parse_qs(urllib.parse.urlparse(url).query).get('uddg')
        url = real[0] if real else url
        if not url.startswith('http') or 'duckduckgo.com/y.js' in url:
            continue
        snippet = re.search(r'class="result__snippet"[^>]*>(.*?)</a>', block, re.S)
        results.append((clean(link[2]), url, clean(snippet[1]) if snippet else ''))
        if len(results) == 6:
            return results
    return results


def wiki_results(query):
    params = urllib.parse.urlencode({'action': 'query', 'list': 'search', 'srsearch': query, 'srlimit': 5, 'format': 'json'})
    data = json.loads(web_get('https://en.wikipedia.org/w/api.php?' + params, timeout=6))
    hits = (data.get('query') or {}).get('search') or []
    return [(r['title'], 'https://en.wikipedia.org/wiki/' + urllib.parse.quote(r['title'].replace(' ', '_')),
             clean_text(r['snippet'])) for r in hits]


def clean_text(t):
    return html.unescape(re.sub(r'<[^>]+>', ' ', t or '')).strip()


def bing_results(query):
    raw = web_get('https://www.bing.com/search?' + urllib.parse.urlencode({'q': query, 'format': 'rss', 'adlt': 'off'}), timeout=7)
    found = []
    for item in re.findall(r'<item>(.*?)</item>', raw.decode('utf-8', 'ignore'), re.S)[:6]:
        def get(name, block=item):
            return clean_text(''.join(re.findall(f'<{name}>(.*?)</{name}>', block, re.S)[:1]))
        link = get('link')
        if link.startswith(('http://', 'https://')):
            found.append((get('title'), link, get('description')))
    return found


def short_date(value):
    """'12 Dec 2026' from an ISO or RSS date, or '' when it cannot be read."""
    value = str(value or '').strip()
    try:
        return f'{datetime.fromisoformat(value[:10]):%d %b %Y}'
    except ValueError:
        pass
    try:
        return f'{parsedate_to_datetime(value):%d %b %Y}'
    except (TypeError, ValueError):
        return ''


# Words that ask for news without saying what about
_NEWS_PHRASES = re.compile(
    r"(?i)\b(?:what(?:['’]?s| is)? happen(?:ing|ed)|(?:what(?:['’]?s| is)? )?going on|updates? (?:on|about)|current (?:affairs?|events)|breaking news|this week|right now|"
    r"today(?:['’]?s)?|headlines?|news)\b")
_NEWS_EDGES = set("what what's whats is are the a an of in on about for me tell show give get some any "
                  "latest recent current world with".split())


def news_topic(query):
    """What the news should be about, or '' when the query only asks for news in general.
    Filler is removed from the two ends only, so names such as 'world cup' stay whole."""
    words = re.findall(r"[^\s?!,]+", _NEWS_PHRASES.sub(' ', query))
    words = [w.rstrip('.') for w in words]
    keep = [i for i, w in enumerate(words) if w.lower().replace('’', "'") not in _NEWS_EDGES]
    if not keep:
        return ''
    first, last = keep[0], keep[-1]
    if first and words[first - 1].lower() == 'world':   # 'world cup', 'world bank'
        first -= 1
    return ' '.join(words[first:last + 1])


def google_news(query, limit=6):
    """Google News RSS (no key). An empty topic gives the top headlines."""
    topic = news_topic(query)
    base = 'https://news.google.com/rss'
    if topic:
        base += '/search?' + urllib.parse.urlencode({'q': f'{topic} when:7d', 'hl': 'en-IN', 'gl': 'IN', 'ceid': 'IN:en'})
    else:
        base += '?hl=en-IN&gl=IN&ceid=IN:en'
    raw = web_get(base, timeout=7).decode('utf-8', 'ignore')
    found = []
    for item in re.findall(r'<item>(.*?)</item>', raw, re.S)[:limit]:
        def get(name, block=item):
            return clean_text(''.join(re.findall(f'<{name}[^>]*>(.*?)</{name}>', block, re.S)[:1]))
        link, title = get('link'), get('title')
        if link.startswith(('http://', 'https://')):
            found.append((title, link, title, short_date(get('pubDate'))))
    return found


def video_results(query, limit=6):
    """(title, url, snippet) of video search results via DDGS."""
    try:
        from ddgs import DDGS

        with DDGS() as ddgs:
            raw = ddgs.videos(query[:250], max_results=limit, safesearch='off') or []
        return [(v.get('title') or 'Video', v['content'], (v.get('description') or '')[:300])
                for v in raw if v.get('content')][:limit]
    except Exception:
        log.warning('Video search failed', exc_info=True)
        return []


def news_results(query, limit=6):
    """(title, url, snippet, date) of recent news: DDGS news, then Google News."""
    try:
        from ddgs import DDGS

        topic = news_topic(query) or 'world'
        with DDGS() as ddgs:
            raw = ddgs.news(topic[:250], max_results=limit, timelimit='w', safesearch='off') or []
        raw = sorted(raw, key=lambda r: str(r.get('date', '')), reverse=True)
        found = [(clean_text(r.get('title', '')), r['url'], clean_text(r.get('body', '')), short_date(r.get('date')))
                 for r in raw if str(r.get('url', '')).startswith(('http://', 'https://'))]
    except Exception:
        log.warning('DDGS news failed, using Google News', exc_info=True)
        found = []
    return found or google_news(query, limit)


def reddit_results(query, limit=10):
    found = ddgs_text_results(f'{query[:220]} site:reddit.com', limit)
    return [r for r in found if (urllib.parse.urlsplit(r[1]).hostname or '').endswith('reddit.com')][:6]


def serper_results(query, limit=8):
    """(title, url, snippet) Google results through serper.dev. Empty without SERPER_API_KEY."""
    key = os.environ.get('SERPER_API_KEY', '').strip()
    if not key:
        return []
    request = urllib.request.Request(
        'https://google.serper.dev/search', data=json.dumps({'q': query[:390], 'num': 10}).encode(),
        headers={'Content-Type': 'application/json', 'X-API-KEY': key})
    with urllib.request.urlopen(request, timeout=8) as response:
        data = json.load(response)
    return [(r.get('title') or r['link'], r['link'], (r.get('snippet') or '')[:500])
            for r in data.get('organic') or [] if r.get('link')][:limit]


def link_results(query, count):
    """Up to count (title, url, snippet) links: Serper first, then fallback engines."""
    found, seen = [], set()
    q_low = (query or '').lower()
    for engine in (
        lambda q: serper_results(q, count + 5),
        lambda q: ddgs_text_results(q, count + 5),
        ddg_results,
        bing_results,
        wiki_results,
    ):
        try:
            hits = engine(query)
        except Exception as e:
            log.warning('Link search engine failed: %s: %s', type(e).__name__, e)
            continue
        for hit in hits:
            key = _norm_key(hit[1])
            host = (urllib.parse.urlsplit(hit[1]).hostname or '').lower()
            if _is_dropped_host(host, q_low):
                continue
            relevant = not _checkable(query) or _overlap_score(query, hit[0], hit[2], hit[1]) >= 0.15
            if key and key not in seen and relevant:
                seen.add(key)
                found.append(hit)
        if len(found) >= count:
            break
    return found[:count]


PAGE_DATE = re.compile(r'(?:article:modified_time|article:published_time|dateModified|datePublished)'
                       r'["\']?\s*(?:content=|:)\s*["\'](\d{4}-\d{2}-\d{2})', re.I)


def page_date(url):
    """The date a page says it was published or changed, or ''."""
    try:
        req = urllib.request.Request(url, headers={'User-Agent': BROWSER_UA})
        with urllib.request.urlopen(req, timeout=3.5) as r:
            found = PAGE_DATE.search(r.read(220000).decode('utf-8', 'ignore'))
    except Exception:
        return ''
    return short_date(found[1]) if found else ''


_SEARCH_STOP = {
    'the', 'and', 'for', 'are', 'but', 'not', 'you', 'all', 'any', 'can', 'was', 'has', 'have', 'this', 'that',
    'with', 'from', 'they', 'what', 'when', 'where', 'which', 'who', 'whom', 'why', 'how', 'is', 'in', 'on', 'at',
    'to', 'of', 'by', 'as', 'an', 'be', 'or', 'it', 'if', 'about', 'into', 'than', 'then', 'does', 'did',
}
# Generic intent/modifier words that alone must NEVER satisfy relevance (prevents "Best Buy" matching "Best Anime sites")
_GENERIC_MODIFIERS = {
    'best', 'top', 'good', 'great', 'better', 'free', 'new', 'latest', 'list', 'site', 'sites',
    'website', 'websites', 'app', 'apps', 'online', 'guide', 'review', 'reviews', 'watch', 'read',
    'find', 'show', 'give', 'tell', 'like', 'similar', 'alternatives', 'alternative', 'streaming',
    '2023', '2024', '2025', '2026', '2027',
}
# Sites that answer almost no real question: dropped unless the query names them
_DICT_HOSTS = (
    'cambridge.org', 'merriam-webster.com', 'dictionary.com', 'thesaurus.com',
    'oxfordlearnersdictionaries.com', 'collinsdictionary.com', 'vocabulary.com', 'wordreference.com',
)
_RETAIL_HOSTS = (
    'bestbuy.com', 'walmart.com', 'target.com', 'homedepot.com', 'lowes.com', 'costco.com',
)
_LOW_VALUE_HOSTS = (
    'whatsapp.com', *_DICT_HOSTS, *_RETAIL_HOSTS, 'youtube.com', 'youtu.be',
    'wikihow.com', 'brainly.', 'chegg.com', 'pinterest.', 'facebook.com', 'instagram.com', 'tiktok.com',
)
_DICT_INTENT = re.compile(r'(?i)\b(?:defin(?:e|ition)|meaning|dictionary|synonym|antonym|spell(?:ing)?|pronounc)\b')
_RETAIL_INTENT = re.compile(r'(?i)\b(?:best\s*buy|walmart|target|home\s*depot|lowe\'?s|costco|store\s*locator|near\s*me)\b')
_SPAM_HOSTS = ('pinterest.com', 'facebook.com', 'instagram.com', 'tiktok.com', 'quora.com', 'yandex.', 'google.com/aclk')
_AUTH_HINTS = ('.gov', '.edu', 'wikipedia.org', 'github.com', 'docs.', 'developer.', 'python.org', 'mozilla.org',
               'reuters.com', 'apnews.com', 'bbc.', 'nature.com', 'arxiv.org', 'stackoverflow.com')


def _is_dropped_host(host, q_low):
    h = (host or '').lower()
    if any(d in h for d in _DICT_HOSTS) and not _DICT_INTENT.search(q_low):
        return True
    if any(r in h for r in _RETAIL_HOSTS) and not _RETAIL_INTENT.search(q_low):
        return True
    if any(lv in h for lv in _LOW_VALUE_HOSTS) and not any(lv.split('.')[0] in q_low for lv in _LOW_VALUE_HOSTS):
        return True
    return False


def _stem(word):
    w = word.lower()
    if len(w) > 4 and w.endswith('ies'):
        return w[:-3] + 'y'
    if len(w) > 4 and w.endswith('ing'):
        return w[:-3]
    if len(w) > 3 and w.endswith('es'):
        return w[:-2]
    if len(w) > 3 and w.endswith('s') and not w.endswith('ss'):
        return w[:-1]
    return w


def _query_tokens(text):
    return [_stem(w) for w in re.findall(r'\w+', (text or '').lower())
            if len(w) >= 2 and w not in _SEARCH_STOP and (len(w) >= 3 or w.isdigit())]


def page_text(url, max_chars=2400):
    """Fast, low-RAM HTML text extraction prioritizing <article>/<main> and meta description over boilerplate."""
    raw = ''
    try:
        req = urllib.request.Request(url, headers=browser_headers(url))
        with urllib.request.urlopen(req, timeout=3.5) as r:
            if 'html' not in (r.headers.get('Content-Type') or '').lower():
                return ''
            raw_bytes = r.read(220000)
        if is_bot_challenge(raw_bytes):
            raw_bytes, _, _, _ = cffi_get(url, timeout=6, max_bytes=220000)
        raw = raw_bytes.decode('utf-8', 'ignore')
    except HTTPError as e:
        if e.code in RETRY_STATUSES:
            try:
                raw_bytes, resp_headers, _, _ = cffi_get(url, timeout=6, max_bytes=220000)
                ctype = next((v for k, v in resp_headers.items() if k.lower() == 'content-type'), '')
                if ctype and 'html' not in ctype.lower():
                    return ''
                raw = raw_bytes.decode('utf-8', 'ignore')
            except Exception:
                return ''
        else:
            return ''
    except Exception:
        return ''
    meta_desc = ''
    md = re.search(r'(?is)<meta[^>]+(?:name|property)=["\'](?:description|og:description)["\'][^>]+content=["\']([^"\']+)["\']', raw)
    if md:
        meta_desc = ' '.join(clean_text(md.group(1)).split())
    cleaned = re.sub(r'(?is)<(script|style|nav|header|footer|aside|noscript|svg|form)\b.*?</\1>', ' ', raw)
    # Focus on <main> or <article> when available to avoid cookie/sidebar noise
    focused = re.search(r'(?is)<(article|main)\b[^>]*>(.*?)</\1>', cleaned)
    region = focused.group(2) if focused and len(focused.group(2)) > 400 else cleaned
    paras = [' '.join(clean_text(p).split())
             for p in re.findall(r'(?is)<(?:p|li|td|h2|h3)\b[^>]*>(.*?)</(?:p|li|td|h2|h3)>', region)]
    body = ' '.join(p for p in paras if len(p) > 35 and 'cookie' not in p.lower()[:40])
    if meta_desc and meta_desc[:60].lower() not in body[:200].lower():
        body = f'{meta_desc} {body}'.strip()
    return body[:max_chars]


def _norm_key(url):
    p = urllib.parse.urlsplit(url or '')
    return (p.netloc.removeprefix('www.').lower() + p.path.rstrip('/')).lower()


def _overlap_score(query, title, snippet, url=''):
    q_tokens = _query_tokens(query)
    if not q_tokens:
        return 0.0
    q_set = set(q_tokens)
    t_set = set(_query_tokens(title))
    s_set = set(_query_tokens(snippet))
    u_set = set(_query_tokens(urllib.parse.urlsplit(url).path))
    all_hit = t_set | s_set | u_set
    # Core topic gate: generic modifiers ("best", "top", "sites", etc.) alone must not pass relevance
    core_tokens = {t for t in q_set if t not in {_stem(w) for w in _GENERIC_MODIFIERS}}
    if core_tokens and not (core_tokens & all_hit):
        return 0.0
    title_hit = len(q_set & t_set) / len(q_set)
    snip_hit = len(q_set & s_set) / len(q_set)
    url_hit = len(q_set & u_set) / len(q_set)
    score = 0.55 * title_hit + 0.35 * snip_hit + 0.15 * url_hit
    # Exact phrase match boost (full intact query)
    q_phrase = ' '.join(re.findall(r'\w+', (query or '').lower()))
    if len(q_phrase) >= 6:
        hay = ' '.join(re.findall(r'\w+', f'{title} {snippet}'.lower()))
        if q_phrase in hay:
            score += 0.40
    # Freshness year match boost (e.g. "2026" in query)
    years = re.findall(r'\b20\d{2}\b', query or '')
    if years and any(y in f'{title} {snippet}' for y in years):
        score += 0.20
    return score


def _checkable(query):
    """True when word overlap can judge relevance: an English query with real words in it."""
    return query.isascii() and bool(_query_tokens(query))


SEARCH_SECONDS = 4.5   # engines slower than this are left out


def gather_rich(query):
    """Serper-first web search with fallback to parallel multi-engine search, URL deduplication,
    consensus & relevance ranking, and smart page scraping. Returns (results, material, meta)."""
    ok, failed, raw_hits = [], [], []
    # 1. Try Serper first (primary backend)
    main_hits = []
    try:
        main_hits = serper_results(query, limit=8)
    except Exception:
        log.warning('Serper general search failed', exc_info=True)
    if main_hits:
        ok.append('Serper')
        for rank, hit in enumerate(main_hits):
            raw_hits.append((hit, 0, rank, 'Serper'))
        health.report('Serper', True)
    elif os.environ.get('SERPER_API_KEY'):
        failed.append('Serper')
        health.report('Serper', False)

    # Check if Serper alone already produced enough relevant hits
    q_low = (query or '').lower()
    main_relevant = [
        h for h in main_hits
        if not _is_dropped_host((urllib.parse.urlsplit(h[1]).hostname or '').lower(), q_low)
        and (not _checkable(query) or _overlap_score(query, h[0], h[2], h[1]) >= 0.15)
    ]

    if len(main_relevant) < 3:
        engines = (
            ('DDGS', ddgs_text_results),
            ('DuckDuckGo', ddg_results),
            ('Bing', bing_results),
            ('Wikipedia', wiki_results),
        )
        engines = health.usable(engines)
        pool = ThreadPoolExecutor(max_workers=len(engines))
        futures = {pool.submit(fn, query): (idx + 1, name) for idx, (name, fn) in enumerate(engines)}
        try:
            done, _ = wait(futures, timeout=SEARCH_SECONDS)
            for fut in futures:
                idx, name = futures[fut]
                try:
                    if fut not in done:
                        raise TimeoutError
                    res = fut.result()
                    if res:
                        ok.append(name)
                        for rank, hit in enumerate(res):
                            raw_hits.append((hit, idx, rank, name))
                    else:
                        failed.append(name)
                except Exception:
                    failed.append(name)
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        for name, _ in engines:
            health.report(name, name in ok)

    # Deduplicate by normalized URL, track cross-engine consensus, and compute composite relevance score
    by_key = {}
    engine_hits = {}
    for (title, url, snippet), idx, rank, name in raw_hits:
        key = _norm_key(url)
        if not key or 'duckduckgo.com/y.js' in url:
            continue
        engine_hits.setdefault(key, set()).add(name)
        if key not in by_key or len(snippet) > len(by_key[key][0][2]):
            by_key[key] = ((title, url, snippet), idx, rank, name)

    q_low = (query or '').lower()
    wants_social = any(h.split('.')[0] in q_low for h in _SPAM_HOSTS)
    scored = []
    for key, ((title, url, snippet), idx, rank, name) in by_key.items():
        rel = _overlap_score(query, title, snippet, url)
        consensus = 0.22 * (len(engine_hits[key]) - 1)
        host = (urllib.parse.urlsplit(url).hostname or '').lower()
        if _is_dropped_host(host, q_low):
            continue
        auth_boost = 0.08 if any(h in host for h in _AUTH_HINTS) else 0.0
        spam_pen = -0.25 if (not wants_social and any(h in host for h in _SPAM_HOSTS)) else 0.0
        wiki_pen = -0.14 if name == 'Wikipedia' and any(e != 'Wikipedia' for e in ok) else 0.0
        score = rel + consensus + auth_boost + spam_pen + wiki_pen + (0.06 if idx == 0 else 0.0) - 0.02 * rank
        scored.append((score, rel, (title, url, snippet)))

    scored.sort(key=lambda item: -item[0])
    # Drop clearly zero-relevance junk when we have at least 2 real matches
    strong = [item for item in scored if item[1] >= 0.15]
    chosen = strong if len(strong) >= 2 else scored
    if _checkable(query):   # unrelated pages (an engine's own home pages, say) must never be summarised
        chosen = strong
    results = [hit for _, _, hit in chosen[:6]]
    wiki_only = bool(ok) and ok == ['Wikipedia']

    pages = []
    if results:
        with ThreadPoolExecutor(max_workers=min(4, len(results[:4]))) as pp:
            pages = list(pp.map(page_text, [u for _, u, _ in results[:4]]))

    blocks = []
    fetched_pages = 0
    for n, (title, url, snippet) in enumerate(results):
        body = pages[n][:1900] if n < len(pages) else ''
        if body:
            fetched_pages += 1
        blocks.append(f'[{n + 1}] {title} ({urllib.parse.urlsplit(url).netloc})\n{snippet}\n{body}'.strip())

    meta = {
        'engines_ok': ok,
        'engines_failed': failed,
        'wiki_only': wiki_only,
        'fetched_pages': fetched_pages,
        'result_count': len(results),
    }
    return results, '\n\n'.join(blocks), meta


def get_text(url):
    """Plain text of a URL, for simple text APIs such as the weather service."""
    req = urllib.request.Request(url, headers={'User-Agent': 'curl/8'})
    with urllib.request.urlopen(req, timeout=10) as r:
        return r.read().decode()
