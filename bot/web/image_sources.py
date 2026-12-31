"""One candidate search per picture source."""
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from bot.web import net, webimages
from bot.web.download import match_score


def bing_candidates(query):
    return webimages.engine_candidates('Bing', query)


def ddg_html_candidates(query):
    return webimages.engine_candidates('DuckDuckGo', query)


PINTEREST_API = 'https://pinterest-api-bay.vercel.app/v5/pins/search?'


def pinterest_candidates(query):
    """Pins in Pinterest's own order, from the keyless API."""
    params = urllib.parse.urlencode({'query': query[:200], 'count': 30, 'compact': 'true'})
    items = net.fetch_json(PINTEREST_API + params, timeout=7).get('items') or []
    out = []
    for pin in items:
        image = str(pin.get('image') or '')
        if not image.startswith('https://'):
            continue
        title = str(pin.get('title') or '').strip()[:120]
        out.append((match_score(query, title), title or query, 'Pinterest', [image], pin.get('url') or image))
    return out


def _wiki_summary(title, query):
    try:
        summary = net.fetch_json('https://en.wikipedia.org/api/rest_v1/page/summary/' +
                                 urllib.parse.quote(title.replace(' ', '_'), safe=''), timeout=6)
    except Exception:
        return None
    if summary.get('type') == 'disambiguation':   # "Mercury" and the like: not one subject
        return None
    original = (summary.get('originalimage') or {}).get('source')
    thumb = (summary.get('thumbnail') or {}).get('source')
    urls = [u for u in (original, thumb) if u]
    if not urls:
        return None
    page_title = summary.get('title') or title
    page_url = ((summary.get('content_urls') or {}).get('desktop') or {}).get('page') or ''
    return (match_score(query, page_title), page_title, 'Wikipedia', urls, page_url or urls[0])


def wikipedia_candidates(query):
    try:
        found = [title for title, _, _ in net.wiki_results(query)[:3]]
    except Exception:
        found = []
    titles, seen = [], set()
    for t in [query] + found:
        k = t.strip().lower()
        if k and k not in seen:
            seen.add(k)
            titles.append(t)
    out = []
    with ThreadPoolExecutor(max_workers=min(4, max(1, len(titles)))) as pool:
        for res in pool.map(lambda t: _wiki_summary(t, query), titles):
            if res:
                out.append(res)
    return out


