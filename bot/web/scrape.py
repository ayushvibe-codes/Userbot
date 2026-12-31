"""Targeted .img scraping: pictures from a web page, a site, a site's own search, or a picture's own address.

Only http and https are read, and never an address on a private or local network: every address is checked
before it is requested, including each redirect target.

A page's pictures are found in every place a site may put them: picture and lazy-loading attributes, srcset
(the largest size), <picture> sources, CSS background images, image links, og:image and twitter:image, and any
picture address written into the page's HTML or scripts (how JavaScript sites list theirs). Pictures are matched
to the query by their alt text and file name; when that finds nothing but the page itself is about the query,
its pictures are used; when the homepage has no match, the site's own search page is tried. Pinterest pins are
taken at their original size, and a Pinterest search uses Pinterest's own search page.
Pictures are requested with the page as the Referer, as a browser does, so image hosts that check it still serve them.
"""
import concurrent.futures
import importlib
import ipaddress
import json
import logging
import re
import socket
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser


from bot.web import net, pictures

log = logging.getLogger(__name__)

SITE = re.compile(r'(?:https?://)?(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,24}(?::\d{1,5})?(?:[/?#]\S*)?', re.I)
UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) '
    'AppleWebKit/537.36 (KHTML, like Gecko) '
    'Chrome/131.0.0.0 Safari/537.36'
)
META_IMAGE = {'og:image', 'og:image:secure_url', 'twitter:image', 'twitter:image:src'}
SRC_ATTRS = ('src', 'data-src', 'data-lazy-src', 'data-lazy', 'data-original', 'data-url', 'data-image',
             'data-bg', 'data-background-image', 'data-full-src', 'data-large-file', 'data-zoom-image')
SRCSET_ATTRS = ('srcset', 'data-srcset', 'data-lazy-srcset')
BLOCKED = (401, 403, 429, 451)
MAX_PAGE = 5 * 2 ** 20
MAX_TRIES = 8
STOP = {'the', 'and', 'for', 'with', 'of', 'a', 'an', 'in', 'on', 'to', 'pic', 'picture', 'image', 'photo'}
JUNK = re.compile(
    r'logo|icon|sprite|favicon|avatar|spacer|pixel|tracking|blank\.|'
    r'facebook_share|fb_share|default_open_graph|og[-_]image|twitter[-_]card|share[-_]image|'
    r'social[-_]share|placeholder|no[-_]?image|webapp/',
    re.I,
)
RAW_IMAGE = re.compile(r'https?://[^\s"\'<>\\)]+?\.(?:jpe?g|png|webp|gif)(?:\?[^\s"\'<>\\)]*)?', re.I)
IMAGE_EXT = re.compile(r'\.(?:jpe?g|png|webp|gif)(?:[?#]|$)', re.I)
CSS_URL = re.compile(r'url\(\s*[\'"]?([^\'")]+?)[\'"]?\s*\)', re.I)
PIN_SIZE = re.compile(r'(i\.pinimg\.com/)(?:(\d+)x(\d*)|originals)/', re.I)
WIKI_THUMB = re.compile(r'(https?://upload\.wikimedia\.org/wikipedia/[^/]+)/thumb/([^?#]+?)/\d+px-[^/?#]+', re.I)
# The site's own search pages, tried in order when the homepage has no picture for the query
SITE_SEARCH = ('/search?q={q}', '/search?query={q}', '/?s={q}', '/search/?q={q}')
# Search pages of sites whose home page has no search result: (host pattern, search address with {query})
SEARCH_PAGES = (
    (re.compile(r'(^|\.)pinterest\.[a-z.]+$'), 'https://www.pinterest.com/search/pins/?q={query}'),
)


class ScrapeError(Exception):
    def __init__(self, message, title='No image found'):
        super().__init__(message)
        self.title = title


# Image boards with no dependable way to keep sexual drawings of children out: never read or downloaded from
BLOCKED_DOMAINS = ('rule34', 'r34', 'gelbooru', 'danbooru', 'donmai', 'e621', 'realbooru', 'xbooru', 'tbib',
                   'paheal', 'hypnohub', 'konachan', 'yande', 'sankakucomplex', 'sankakustatic')


def is_blocked_url(url):
    host = (urllib.parse.urlsplit(url or '').hostname or '').lower()
    return any(label in BLOCKED_DOMAINS for label in host.split('.'))


def looks_like_site(word):
    word = word.strip()
    return word.lower().startswith(('http://', 'https://')) or bool(SITE.fullmatch(word))


def _public_only(host, port):
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
    except OSError:
        raise ScrapeError(f'Could not find {host}', 'Site not reachable') from None
    for info in infos:
        try:
            ip = ipaddress.ip_address(info[4][0].split('%')[0])
        except ValueError:
            raise ScrapeError(f'{host} has an address this bot cannot check', 'Invalid URL') from None
        if not ip.is_global:
            raise ScrapeError('That address is on a private network, which is not allowed', 'Invalid URL')


def check_url(url):
    """The address as a full http(s) URL. Raises ScrapeError when it is invalid or points inside a network."""
    url = url.strip()
    if '://' in url and not url.lower().startswith(('http://', 'https://')):
        raise ScrapeError('Only http and https addresses can be read', 'Invalid URL')
    if not url.lower().startswith(('http://', 'https://')):
        url = 'https://' + url
    if is_blocked_url(url):
        raise ScrapeError('This image board is not supported', 'Invalid URL')
    parts = urllib.parse.urlsplit(url)
    try:
        port = parts.port
    except ValueError:
        raise ScrapeError('That web address has a bad port number', 'Invalid URL') from None
    if parts.scheme not in ('http', 'https') or not parts.hostname or any(c.isspace() for c in url):
        raise ScrapeError('That is not a valid web address', 'Invalid URL')
    _public_only(parts.hostname, port or (443 if parts.scheme == 'https' else 80))
    return url


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        check_url(urllib.parse.urljoin(req.full_url, newurl))
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_CheckedRedirects)


def describe(error):
    if isinstance(error, urllib.error.HTTPError):
        return f'HTTP {error.code}' + (', the site blocked the request' if error.code in BLOCKED else '')
    if isinstance(error, TimeoutError) or 'timed out' in str(error).lower():
        return 'timed out'
    if isinstance(error, urllib.error.URLError):
        return f'could not connect ({error.reason})'
    return str(error)[:120] or type(error).__name__


def fetch(url, limit, referer=None):
    """(bytes, content type, final URL) for url. Every redirect is checked. Falls back to curl_cffi
    (impersonate='chrome') with age-gate cookies on 403/429/451/503 or bot-challenge pages."""
    extra = {'Referer': referer} if referer else None
    headers = net.browser_headers(
        url, headers=extra, accept='text/html,image/avif,image/webp,image/*;q=0.9,*/*;q=0.5'
    )
    req = urllib.request.Request(url, headers=headers)
    host = urllib.parse.urlsplit(url).hostname or 'site'

    def _via_cffi():
        data_c, resp_headers, final_c, _ = net.cffi_get(url, headers=headers, timeout=15, max_bytes=limit + 1)
        check_url(final_c)
        ctype_c = next((v for k, v in resp_headers.items() if k.lower() == 'content-type'), '')
        return data_c, ctype_c, final_c

    try:
        with _OPENER.open(req, timeout=12) as r:
            ctype, final = r.headers.get('Content-Type', ''), r.geturl()
            size = (r.headers.get('Content-Length') or '').strip()
            if size.isdigit() and int(size) > limit:
                raise ScrapeError(f'That file is larger than {limit // 2 ** 20} MB', 'Too large')
            data = r.read(limit + 1)
        if 'html' in (ctype or '').lower() and net.is_bot_challenge(data):
            try:
                data, ctype, final = _via_cffi()
            except Exception:
                log.debug('curl_cffi challenge bypass failed for %s', url)
    except ScrapeError:
        raise
    except Exception as e:
        code = e.code if isinstance(e, urllib.error.HTTPError) else None
        if code in net.RETRY_STATUSES:
            try:
                data, ctype, final = _via_cffi()
            except ScrapeError:
                raise
            except Exception as ce:
                log.debug('curl_cffi fallback failed for %s: %s', url, ce)
                blocked = code in BLOCKED
                title = 'Site blocked the request' if blocked else 'Site not reachable'
                raise ScrapeError(f'Could not open {host}: {describe(e)}', title) from e
        else:
            blocked = code in BLOCKED
            title = 'Site blocked the request' if blocked else 'Site not reachable'
            raise ScrapeError(f'Could not open {host}: {describe(e)}', title) from e
    if len(data) > limit:
        raise ScrapeError(f'That file is larger than {limit // 2 ** 20} MB', 'Too large')
    return data, ctype, final


def search_url(host, path, query):
    """The site's own search page for query, when the address is the site's home page and the site has one."""
    if not query or path not in ('', '/'):
        return None
    for pattern, template in SEARCH_PAGES:
        if pattern.search(host.lower()):
            return template.format(query=urllib.parse.quote(query))
    return None


WP_SIZE = re.compile(r'-\d{2,4}x\d{2,4}(\.(?:jpe?g|png|webp|gif))(?=[?#]|$)', re.I)


def pin_urls(url):
    """Prefer the full-resolution original URL when the CDN pattern reveals it, falling back cleanly."""
    out = []
    if 'i.pinimg.com/' in url:
        out.append(PIN_SIZE.sub(r'\g<1>originals/', url, count=1))
        out.append(PIN_SIZE.sub(r'\g<1>736x/', url, count=1))
    elif 'upload.wikimedia.org/' in url and '/thumb/' in url:
        wm = WIKI_THUMB.match(url)
        if wm:
            out.append(f'{wm.group(1)}/{wm.group(2)}')
    else:
        original = WP_SIZE.sub(r'\1', url, count=1)
        if original != url:
            out.append(original)
    out.append(url)
    seen, unique = set(), []
    for u in out:
        if u and u not in seen:
            seen.add(u)
            unique.append(u)
    return tuple(unique)


def _small_pin(url):
    if 's.pinimg.com/' in (url or '').lower():
        return True
    m = PIN_SIZE.search(url or '')
    return bool(m and m.group(2) and int(m.group(2)) <= 150)   # avatars and icons, not pins


def _largest(srcset):
    """Pick the true largest candidate in srcset by parsing actual width (w) or density (x) descriptors."""
    best_url, best_score = '', -1.0
    for item in srcset.split(','):
        parts = item.strip().split()
        if not parts:
            continue
        url = parts[0]
        score = 1.0
        if len(parts) >= 2:
            desc = parts[1].lower()
            if desc.endswith('w'):
                try:
                    score = float(desc[:-1])
                except ValueError:
                    pass
            elif desc.endswith('x'):
                try:
                    score = float(desc[:-1]) * 1000.0
                except ValueError:
                    pass
        if score >= best_score:
            best_score, best_url = score, url
    return [best_url] if best_url else []


class _Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.base, self.meta, self.imgs, self.next = None, [], [], None
        self.title, self.description = '', ''
        self._in_title = self._in_caption = False
        self._caption = ''
        self._figures = []   # for each open <figure>: the indexes of the pictures inside it

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or '') for k, v in attrs}
        if tag == 'base' and a.get('href') and not self.base:
            self.base = a['href']
        elif tag == 'title':
            self._in_title = True
        elif tag == 'figure':
            self._figures.append([])
        elif tag == 'figcaption':
            self._in_caption, self._caption = True, ''
        elif tag == 'meta':
            name = (a.get('property') or a.get('name') or '').lower()
            if name in META_IMAGE and a.get('content'):
                self.meta.append(a['content'].strip())
            if name in ('description', 'og:description') and a.get('content') and not self.description:
                self.description = a['content']
        elif tag == 'link' and 'image_src' in a.get('rel', '').lower() and a.get('href'):
            self.meta.append(a['href'])
        elif tag in ('link', 'a') and 'next' in a.get('rel', '').lower().split() and a.get('href') and not self.next:
            self.next = a['href']
        elif tag == 'a' and IMAGE_EXT.search(a.get('href', '')):
            self.imgs.append((a['href'].strip(), a.get('title', '').strip()))
        if tag in ('img', 'source') and any(a.get(k, '').isdigit() and int(a[k]) < 80 for k in ('width', 'height')):
            return   # icons and tracking pixels
        text_about = ' '.join(a.get(k, '') for k in ('alt', 'title', 'aria-label', 'data-caption')).strip()
        added = []
        for key in SRC_ATTRS:
            if a.get(key):
                added.append(len(self.imgs))
                self.imgs.append((a[key].strip(), text_about))
        for key in SRCSET_ATTRS:
            if a.get(key):
                for u in _largest(a[key]):
                    added.append(len(self.imgs))
                    self.imgs.append((u, text_about))
        if a.get('style') and 'url(' in a['style']:
            for u in CSS_URL.findall(a['style']):
                added.append(len(self.imgs))
                self.imgs.append((u.strip(), ''))
        if added and self._figures:
            self._figures[-1].extend(added)

    def handle_endtag(self, tag):
        if tag == 'title':
            self._in_title = False
        elif tag == 'figcaption':
            self._in_caption = False
            caption = ' '.join(self._caption.split())
            if caption and self._figures:
                for index in self._figures[-1]:
                    url, alt = self.imgs[index]
                    self.imgs[index] = (url, f'{alt} {caption}'.strip())
        elif tag == 'figure' and self._figures:
            self._figures.pop()

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        if self._in_caption:
            self._caption += data


BLOCKED_HOSTS = ('facebook.com', 'fb.com', 'twitter.com', 'x.com', 't.co', 'linkedin.com', 'whatsapp.com',
                 'wa.me', 't.me', 'telegram.me', 'pinterest.com', 'pinterest.co.uk', 'reddit.com', 'instagram.com',
                 'tumblr.com', 'vk.com', 'bsky.app', 'threads.net')
SHARE_PATH = re.compile(r'/(?:share|sharer|sharing|intent|pin/create|pin-it|forward|send)(?:/|\.|$|\?)', re.I)
NEXT_PAGE = re.compile(r'<(?:link|a)\b[^>]*rel=["\']?next["\']?[^>]*href=["\']([^"\']+)|'
                       r'<(?:link|a)\b[^>]*href=["\']([^"\']+)["\'][^>]*rel=["\']?next', re.I)


def is_share_link(url):
    """True for a social-network or share/forward link: those are pages, never the picture itself."""
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or '').lower()
    if any(host == h or host.endswith('.' + h) for h in BLOCKED_HOSTS):
        return True
    return bool(SHARE_PATH.search(parts.path + ('?' + parts.query if parts.query else '')))


def _same_picture_key(url):
    """The picture's identity: host and file name without its size (photo-300x200.jpg is the same as photo.jpg)."""
    parts = urllib.parse.urlsplit(url)
    name = re.sub(r'-\d+x\d+(?=\.\w+$)', '', parts.path.rsplit('/', 1)[-1].lower())
    return (parts.hostname or '', name)


JSONLD_SCRIPT = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.I | re.S)


def _walk_jsonld_urls(node, out):
    if isinstance(node, dict):
        for key in ('thumbnailUrl', 'thumbnail', 'contentUrl', 'image'):
            val = node.get(key)
            if isinstance(val, str) and val.strip():
                out.append(val.strip())
            elif isinstance(val, list):
                for item in val:
                    if isinstance(item, str) and item.strip():
                        out.append(item.strip())
                    elif isinstance(item, dict):
                        _walk_jsonld_urls(item, out)
            elif isinstance(val, dict):
                url = val.get('url') or val.get('contentUrl')
                if isinstance(url, str) and url.strip():
                    out.append(url.strip())
        for val in node.values():
            if isinstance(val, (dict, list)):
                _walk_jsonld_urls(val, out)
    elif isinstance(node, list):
        for item in node:
            _walk_jsonld_urls(item, out)


def extract_jsonld_thumbnails(text):
    """Extract thumbnailUrl / image / contentUrl strings from JSON-LD script blocks."""
    urls = []
    for match in JSONLD_SCRIPT.finditer(text or ''):
        raw = match.group(1).strip()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except Exception:
            continue
        _walk_jsonld_urls(payload, urls)
    seen, out = set(), []
    for u in urls:
        if u and u not in seen:
            seen.add(u)
            out.append(u)
    return out


def extract_ytdlp_thumbnails(url):
    """Extract best thumbnail URL(s) and title from a direct media URL using yt-dlp (if installed).
    Returns (thumbnail_urls, title)."""
    try:
        yt_dlp = importlib.import_module('yt_dlp')
    except Exception:
        return [], ''
    opts = {
        'quiet': True,
        'no_warnings': True,
        'skip_download': True,
        'noplaylist': True,
        'extract_flat': False,
        'socket_timeout': 10,
        'http_headers': net.browser_headers(url),
    }
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=False)
    except Exception:
        log.debug('yt-dlp thumbnail extraction failed for %s', url)
        return [], ''
    if not isinstance(info, dict):
        return [], ''
    urls = []
    thumbs = info.get('thumbnails') or []
    ranked = sorted(
        (t for t in thumbs if isinstance(t, dict) and t.get('url')),
        key=lambda t: ((t.get('width') or 0) * (t.get('height') or 0), t.get('preference') or 0),
        reverse=True,
    )
    for t in ranked:
        u = str(t['url']).strip()
        if u.startswith(('http://', 'https://')) and u not in urls:
            urls.append(u)
    top = str(info.get('thumbnail') or '').strip()
    if top.startswith(('http://', 'https://')) and top not in urls:
        urls.insert(0, top)
    title = str(info.get('title') or '').strip()[:120]
    return urls, title


def read_page(data, base):
    """What a page offers: its pictures as (absolute URL, alt text), best first, plus its title, its description,
    and the address of the next page of results when it has one."""
    text = data.decode('utf-8', 'ignore')
    page = _Page()
    try:
        page.feed(text)
    except Exception:
        log.info('Page HTML could not be fully read; using the pictures found so far', exc_info=True)
    root = urllib.parse.urljoin(base, page.base) if page.base else base
    jsonld = extract_jsonld_thumbnails(text)
    raw = [m.group(0).replace('&amp;', '&') for m in RAW_IMAGE.finditer(text.replace('\\/', '/'))]
    seen_urls, seen_pictures, out = set(), set(), []
    # Prioritize real page content images (<img>/<picture>/<figure>/srcset), JSON-LD thumbnailUrl,
    # and raw CDN URLs BEFORE social-sharing meta tags (og:image / twitter:image), which are often generic banners!
    ordered_sources = page.imgs + [(u, '') for u in jsonld] + [(u, '') for u in raw] + [(u, '') for u in page.meta]
    for raw_url, alt in ordered_sources:
        url = urllib.parse.urljoin(root, raw_url)
        if urllib.parse.urlsplit(url).scheme not in ('http', 'https') or url.lower().endswith('.svg'):
            continue
        if url in seen_urls or is_share_link(url) or _small_pin(url) or JUNK.search(urllib.parse.urlsplit(url).path):
            continue
        key = _same_picture_key(url)
        if key in seen_pictures:
            continue
        seen_urls.add(url)
        seen_pictures.add(key)
        out.append((url, alt))
    nxt = None
    match = NEXT_PAGE.search(text)
    if match:
        nxt = urllib.parse.urljoin(root, (match.group(1) or match.group(2)).replace('&amp;', '&'))
    return {'pictures': out, 'title': ' '.join(page.title.split()), 'description': page.description, 'next': nxt}


def _words(text):
    return {w for w in re.findall(r'\w+', (text or '').lower()) if len(w) > 2 and w not in STOP}


def _name(url, query):
    name = urllib.parse.unquote(urllib.parse.urlsplit(url).path.rsplit('/', 1)[-1])
    name = re.sub(r'\.\w{2,5}$', '', name).replace('-', ' ').replace('_', ' ').strip()
    if re.fullmatch(r'(?i)[0-9a-f ]{16,}|[\d ]+', name):   # a file hash or number is not a title
        name = ''
    return (name or query or 'Picture')[:80]


def _origin(url):
    parts = urllib.parse.urlsplit(url)
    return f'{parts.scheme}://{parts.netloc}'


def _open(target, query):
    """Fetch the page (or the site's search page). Returns (bytes, content type, final URL, host, is_search)."""
    start = check_url(target)
    parts = urllib.parse.urlsplit(start)
    search = search_url(parts.hostname or '', parts.path, query)
    data, ctype, final = fetch(search or start, pictures.MAX_BYTES)
    host = urllib.parse.urlsplit(final).hostname or 'site'
    return data, ctype, final, host, bool(search)


def _page_picks(data, base, query, is_search, host):
    """Candidate pictures on a page as (urls to try in order, alt text), best first."""
    page = read_page(data[:MAX_PAGE], base)
    found = page['pictures']
    is_pinterest = 'pinterest.' in (host or '').lower() or 'pin.it' in (host or '').lower()
    if is_pinterest:
        # Strictly accept genuine i.pinimg.com pin images ONLY — reject s.pinimg.com, facebook share previews, etc.
        pin_only = [(url, alt) for url, alt in found if 'i.pinimg.com/' in url.lower() and not _small_pin(url)]
        found = pin_only
    picks = [(pin_urls(url), alt) for url, alt in found]
    if not picks:
        raise ScrapeError(f'{host} has no pictures this bot can read')
    if query and not is_search:   # a site's own search page is already relevant: only other pages are filtered
        words = _words(query)
        scored = []
        for n, (urls, alt) in enumerate(picks):
            hits = sum(1 for w in words if w in f'{alt} {_name(urls[0], "")}'.lower())
            if hits:
                scored.append((-hits, n, (urls, alt)))
        if scored:
            picks = [pick for _, _, pick in sorted(scored, key=lambda item: item[:2])]
        elif not (words & _words(f"{page['title']} {page['description']}")):
            raise ScrapeError(f'No picture on {host} matched {query[:60]!r}')
        # else: the page itself is about the query, so its pictures are the answer
    return picks


def _site_search(origin, query, host):
    """The site's own search pages: the first one that has pictures for the query wins."""
    for template in SITE_SEARCH:
        try:
            data, ctype, final = fetch(origin + template.format(q=urllib.parse.quote(query)), MAX_PAGE)
        except ScrapeError:
            continue
        if 'html' not in ctype.lower():
            continue
        try:
            return _page_picks(data, final, query, True, host)
        except ScrapeError:
            continue
    raise ScrapeError(f'No picture on {host} matched {query[:60]!r}')


def _more_pages(picks, data, final, host, max_pages=2):
    """Picks from the next pages of results (at most max_pages more), without duplicates."""
    seen = {_same_picture_key(urls[0]) for urls, _ in picks}
    url = read_page(data[:MAX_PAGE], final)['next']
    for _ in range(max_pages):
        if not url:
            break
        try:
            more, ctype, final_more = fetch(url, MAX_PAGE)
        except ScrapeError:
            break
        if 'html' not in ctype.lower():
            break
        page = read_page(more[:MAX_PAGE], final_more)
        for found, alt in page['pictures']:
            if _same_picture_key(found) not in seen:
                seen.add(_same_picture_key(found))
                picks.append((pin_urls(found), alt))
        url = page['next']
    return picks


NOT_PICTURE = ('.js', '.mjs', '.css', '.json', '.map', '.html', '.htm', '.xml', '.php', '.woff', '.woff2', '.ttf')


def _fetch_first(urls, referer=None):
    """(bytes, URL) from the first of urls that downloads as a picture. Raises ScrapeError with the reasons."""
    errors = []
    for url in urls:
        if url.split('?', 1)[0].split('#', 1)[0].lower().endswith(NOT_PICTURE):
            continue   # a script, style sheet or page listed among the pictures, never a picture
        try:
            check_url(url)
            picture, ctype, _ = fetch(url, pictures.MAX_BYTES, referer)
            kind = (ctype or '').split(';', 1)[0].strip().lower()
            if kind and kind != 'application/octet-stream' and not kind.startswith('image/'):
                raise ScrapeError(f'the address sent {kind}, not a picture', 'No image found')   # e.g. a web page
            pictures.check_usable(picture)
            return picture, url
        except Exception as e:
            errors.append(describe(e))
            log.info('Picture %s could not be used: %s', url, errors[-1])
    raise ScrapeError(errors[-1] if errors else 'no address to try', 'Site blocked the request'
                      if any('blocked' in e for e in errors) else 'No image found')


def scrape_many(target, query, count):
    """Up to count pictures from target, matching query if given, best first.
    Returns [(bytes, picture URL, page URL, title)]. Raises ScrapeError with a reason the person can read."""
    data, ctype, final, host, is_search = _open(target, query)
    if ctype.lower().startswith('image/'):   # the address is a picture itself
        try:
            pictures.image_ext(data)
        except pictures.BadPicture as e:
            raise ScrapeError(str(e)) from e
        return [(data, final, final, _name(final, query))]
    if 'html' not in ctype.lower():
        raise ScrapeError(f'{host} is not a web page or a picture, so there is nothing to read')
    try:
        picks = _page_picks(data, final, query, is_search, host)
    except ScrapeError:
        if not query and urllib.parse.urlsplit(final).path not in ('', '/'):
            yt_urls, yt_title = extract_ytdlp_thumbnails(final)
            if yt_urls:
                picture, url = _fetch_first(yt_urls, final)
                return [(picture, url, final, yt_title or _name(url, query))]
        if not query or is_search:
            raise
        picks = _site_search(_origin(final), query, host)   # the homepage had nothing: try the site's search
    if count > 1 and len(picks) < count * 2 and (is_search or not query):
        picks = _more_pages(picks, data, final, host)   # a count that the first page cannot fill: read on
    if count == 1:
        errors = []
        for urls, alt in picks[:MAX_TRIES]:
            try:
                picture, url = _fetch_first(urls, final)
                return [(picture, url, final, alt[:80] or _name(urls[0], query))]
            except ScrapeError as e:
                errors.append(str(e))
        # Multi-layer fallback: try yt-dlp for direct video/media pages before giving up
        if urllib.parse.urlsplit(final).path not in ('', '/'):
            yt_urls, yt_title = extract_ytdlp_thumbnails(final)
            if yt_urls:
                try:
                    picture, url = _fetch_first(yt_urls, final)
                    return [(picture, url, final, yt_title or _name(url, query))]
                except ScrapeError as e:
                    errors.append(str(e))
        raise ScrapeError(f'Found {len(picks)} pictures on {host}, but none could be downloaded '
                          f'({errors[0] if errors else ""})',
                          'Site blocked the request' if any('blocked' in e for e in errors) else 'No image found')

    def attempt(pick):
        urls, alt = pick
        try:
            picture, url = _fetch_first(urls, final)
            return picture, url, alt[:80] or _name(urls[0], query)
        except ScrapeError:
            return None

    ranked = picks[:count * 3]   # a few spares, in case some downloads fail
    with concurrent.futures.ThreadPoolExecutor(min(len(ranked), 8)) as pool:
        got = list(pool.map(attempt, ranked))
    out = [(picture, url, final, title) for item in got if item for picture, url, title in [item]][:count]
    if not out:
        raise ScrapeError(f'No picture on {host} could be downloaded')
    return out


def scrape(target, query):
    """One picture from target, matching query if given. Returns (bytes, picture URL, page URL, title)."""
    return scrape_many(target, query, 1)[0]
