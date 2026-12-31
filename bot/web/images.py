"""Rewritten `.img` engine: fast, unrestricted image search & scraping with automatic thumbnail fallback.

Supported syntax:
- `.img <query>`                      — Google, Yandex, Pinterest, Bing, DuckDuckGo, then Wikipedia
- `.img (source) <query>`             — force a source (google, yandex, pinterest, bing, ddg, wiki)
- `.img <n> <query>`                  — send n images (1–10)
- `.img (source) <n> <query>`         — force a source and send n images (1–10)
- `.img <site> [n] [query]`           — scrape images directly from any website or URL
- Add `hd` anywhere to send original uncompressed files as documents.

When a full-resolution image URL is blocked, broken, slow, or invalid, its thumbnail URL is
automatically tried next with relaxed size checks so scraping rarely comes back empty.
"""
import asyncio
import html
import logging
import os
import re
import shutil
import tempfile
import urllib.parse
from concurrent.futures import ThreadPoolExecutor

from PIL import Image
from telethon import types, utils
from telethon.errors import FloodWaitError

from bot.commands.registry import Command
from bot.core import links, markup, settings, state, ui
from bot.web import pictures, scrape, webimages
from bot.web.download import _origin_of, _unpack_candidate, save_best, save_first_ok
from bot.web.image_sources import (_wiki_summary, bing_candidates, ddg_html_candidates, pinterest_candidates,
                                   wikipedia_candidates)

log = logging.getLogger(__name__)

ENOUGH_GOOD = 3            # this many matching pictures and the sources further down are not asked
# a site failure these titles describe can be worked around with search-engine copies
SITE_FAILURES = ('Site blocked the request', 'Site not reachable', 'No image found')
MAX_ALBUM = 10             # Telegram max album size


# ================= individual source scrapers =================


def auto_image(query, dest):
    return save_best(gather_candidates(query), dest)


def pinterest_image(query, dest):
    return save_best(pinterest_candidates(query), dest)


def bing_image(query, dest):
    return save_best(bing_candidates(query), dest)


def ddg_html_image(query, dest):
    return save_best(ddg_html_candidates(query), dest)


def wikipedia_image(query, dest):
    return save_best(wikipedia_candidates(query), dest)


def bot_image(query, dest):
    return None   # inline bots are asynchronous: img_cmd handles them


IMAGE_SOURCES = (   # (label, function, accepted aliases after .img), in the order .img asks them
    ('Auto', auto_image, ('auto', 'web')),
    ('Google', bot_image, ('google', 'g', 'gmage', 'gmagebot')),
    ('Yandex', bot_image, ('yandex', 'pic')),
    ('Pinterest', pinterest_image, ('pinterest', 'pin')),
    ('Bing', bing_image, ('bing',)),
    ('DuckDuckGo', ddg_html_image, ('ddg', 'duckduckgo')),
    ('Wikipedia', wikipedia_image, ('wikipedia', 'wiki')),
)
IMAGE_SOURCE_NAMES = {alias: (label, fn) for label, fn, aliases in IMAGE_SOURCES for alias in aliases}
CANDIDATES = {
    'Pinterest': pinterest_candidates,
    'Bing': bing_candidates,
    'DuckDuckGo': ddg_html_candidates,
    'Wikipedia': wikipedia_candidates,
}
WEB_ORDER = tuple(CANDIDATES)   # asked after the bots, strictly in this order


def gather_candidates(query, only=None, want=ENOUGH_GOOD):
    """Candidates from the named source, else from each web source in turn until `want` of them match.
    Source order is kept, so an earlier source always beats a later one; pictures off the topic go last."""
    name = only[0] if only and only[0] in CANDIDATES else None
    matching, others = [], []
    for source in (name,) if name else WEB_ORDER:
        try:
            found = CANDIDATES[source](query)
        except Exception:
            log.info('%s image search failed', source, exc_info=True)
            continue
        for c in found:
            # Pinterest pins often have no title, so its own search is trusted
            fits = source == 'Pinterest' or webimages.on_topic(query, c[1], c[3][0], c[4])
            (matching if fits else others).append(c)
        if len(matching) >= want:
            break
    seen = set()
    return [c for c in matching + others if not (c[3][0] in seen or seen.add(c[3][0]))]


def top_images(query, count, only=None, folder=None):
    """Download up to `count` images in parallel with automatic thumbnail fallbacks."""
    ranked = gather_candidates(query, only, count)[:max(count * 6, 30)]
    return download_ranked(ranked, count, folder or tempfile.mkdtemp())


def download_ranked(ranked, count, folder):
    """Save up to `count` of the ranked candidates into `folder`. Returns [(path, title, credit, page_url)]."""
    def fetch(i):
        dest = os.path.join(folder, f'pick{i}.jpg')
        _, _, _, urls, page_url = _unpack_candidate(ranked[i])
        if save_first_ok(urls, dest, referer=_origin_of(page_url) or None):
            return (i, dest)
        return None

    saved, start = [], 0
    with ThreadPoolExecutor(max_workers=4) as pool:        # a few downloads at a time keeps RAM low
        while start < len(ranked) and len(saved) < count:   # and stops as soon as there are enough
            batch = range(start, min(len(ranked), start + count - len(saved) + 1))
            saved += [item for item in pool.map(fetch, batch) if item]
            start = batch.stop
    picks = []
    for i, dest in saved[:count]:
        _, title, credit, _, page_url = _unpack_candidate(ranked[i])
        picks.append((pictures.real_path(dest), title, credit, page_url))
    return picks


def thumbnail_fallback(query, dest):
    """The last resort when nothing could be scraped: Bing's own thumbnail for the words, served straight from
    Bing's picture server, so no result page or blocked site is involved. Returns (title, credit, page_url)."""
    words = urllib.parse.urlencode({'q': query[:100], 'w': 1000, 'h': 1000, 'pid': 'Api', 'adlt': 'off'})
    urls = [f'https://tse{n}.mm.bing.net/th?{words}' for n in (1, 2)]
    if not save_first_ok(urls, dest):
        return None, None, ''
    page = 'https://www.bing.com/images/search?' + urllib.parse.urlencode({'q': query[:100], 'adlt': 'off'})
    return query, 'Bing thumbnail', page


def find_one(query, dest, only=None):
    """lookup_image, then the thumbnail fallback. A source the person named is the only one used."""
    title, credit, page_url = lookup_image(query, dest, only)
    if not title and not only:
        title, credit, page_url = thumbnail_fallback(query, dest)
    return title, credit, page_url


def lookup_image(query, dest, only=None):
    """Find and save the best image (with thumbnail fallback). Returns (title, credit, page_url)."""
    if only:
        try:
            res = only[1](query, dest)
            if res:
                return res[0], res[1], (res[3] if len(res) >= 4 else '')
        except Exception:
            log.debug('Forced source %s failed', only[0], exc_info=True)
        return None, None, ''

    ranked = gather_candidates(query)
    res = save_best(ranked, dest)
    if res:
        return res[0], res[1], (res[3] if len(res) >= 4 else '')
    return None, None, ''


MIN_SUBJECT_SCORE = 0.7   # a picture that answers a question must clearly match; no picture beats a wrong one
QUESTION_START = re.compile(r"(?i)^(?:(?:please|pls|hey)\s+)?(?:who\s*(?:is|was|are|'s|s)|what\s*(?:is|was|are|'s|s)|where\s+is|"
                            r"tell\s+me\s+about|show\s+me|explain|define|describe|about)\s+(?:(?:a|an|the)\s+)?")
NOT_A_SUBJECT = re.compile(r'(?i)^(?:who|whose|what|why|how|when|where|which|is|are|was|were|can|could|do|does|did|should|'
                           r'would|will|best|difference)\b')


def guess_subject(question):
    """The thing a short question is about ("Who's Narendra Modi?" -> "Narendra Modi"), or '' when unsure.
    A whole sentence is never used as a picture query: "who" would find the World Health Organization."""
    text = ' '.join((question or '').split()).strip(' ?!.')
    text = QUESTION_START.sub('', text)
    acronym = text.isupper() and len(text.split()) == 1   # WHO the organisation, not the word "who"
    if not text or (NOT_A_SUBJECT.match(text) and not acronym) or len(text.split()) > 5:
        return ''
    return text


def find_image(subject, dest):
    """The picture of one named thing: its Wikipedia article's own picture first, then only close web matches."""
    article = _wiki_summary(subject, subject)   # follows redirects, so other spellings reach the right article
    if article and save_first_ok(article[3], dest):
        return article[2], article[4]
    close = [c for c in gather_candidates(subject) if c[0] >= MIN_SUBJECT_SCORE]
    best = save_best(close, dest)
    return (best[1], best[3]) if best else (None, '')


async def fetch_image_bytes(query):
    """Picture bytes (or None) for embedding inside charts like `.c ask`."""
    tmp = tempfile.mkdtemp()
    try:
        picks = await bot_picks(query, 1, tmp, PIC_FIRST)
        if picks:
            path = picks[0][0]
        else:
            path = os.path.join(tmp, 'embed.jpg')
            if not (await asyncio.to_thread(find_image, query, path))[0]:
                return None
        with open(path, 'rb') as f:
            return f.read()
    except Exception:
        log.info('No picture for the chart', exc_info=True)
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def meta_line(path, url):
    """'Source: WIDTHxHEIGHT • domain', behind a spoiler."""
    with Image.open(path) as img:
        return _meta(*img.size, url)


def _meta(width, height, url):
    named = next((label for label, prefix in BOT_PAGES.values() if url and url.startswith(prefix)), None)
    domain = html.escape(named or links.label_of(url), False) if url else 'web'
    if url:
        domain = f'<a href="{html.escape(url)}">{domain}</a>'
    size = f'{width}x{height} • ' if width and height else ''
    return f'\n<tg-spoiler>Source: {size}{domain}</tg-spoiler>'


# Inline image bots, asked in this order. Their names are never shown: results carry the public source name.
IMAGE_BOTS = ('gmagebot', 'pic')   # .img
PIC_FIRST = ('pic', 'gmagebot')    # .search and .ask
BOT_PAGES = {'gmagebot': ('Google', 'https://www.google.com/search?tbm=isch&q='),
             'pic': ('Yandex', 'https://yandex.com/images/search?text=')}
BOT_SECONDS = 15        # how long a bot gets to answer
ITEM_SECONDS = 10       # how long one of its pictures gets to download


async def _save_item(item, dest):
    """Save one inline result as a picture. Returns its path, or None for anything else."""
    raw = getattr(item, 'result', None)
    url = str(getattr(getattr(raw, 'content', None), 'url', '') or '')
    if scrape.is_blocked_url(url) or scrape.is_blocked_url(str(getattr(raw, 'url', '') or '')):
        return None
    got = url.startswith(('http://', 'https://')) and await asyncio.to_thread(save_first_ok, [url], dest)
    if not got and (getattr(item, 'photo', None) or getattr(item, 'document', None)):
        path = await item.download_media(file=dest)
        if path and os.path.exists(path) and os.path.getsize(path) > 0:
            if path != dest:
                os.replace(path, dest)
            got = True
    return pictures.real_path(dest) if got else None   # raises for a video or other non-picture


CHAT_BOTS = ('gmagebot',)   # asked by message; @pic is inline only
CHAT_SILENT = 12            # give up when the bot has said nothing at all by then
CHAT_SECONDS = 150          # once it answers "Loading", it can take a minute or two
CHAT_POLL, CHAT_SETTLE = 1.0, 0.8
CHAT_KEEP = 60              # the exchange stays this long, so its pictures can still be copied
ALBUM = 10
NOTHING_FOUND = re.compile(r'(?i)\bno (?:results?|images?)\b|not found|done sending|went wrong|\berror\b|\bfailed\b')
_TIDY_TASKS = set()
ASKED_SECONDS = 45          # an answer is reused this long, so one command never asks a bot twice
_ASKED = {}                 # (bot, query) -> (time, results)


async def _tidy_chat(bot, sent_id):
    """Remove our question and the bot's answers to it, leaving any later search alone."""
    await asyncio.sleep(CHAT_KEEP)
    try:
        later = sorted((m for m in await state.client.get_messages(bot, min_id=sent_id, limit=100)
                        if m.id > sent_id), key=lambda m: m.id)
        next_question = next((m.id for m in later if m.out), float('inf'))
        ids = [sent_id] + [m.id for m in later if not m.out and (
            m.reply_to_msg_id == sent_id or (not m.reply_to_msg_id and m.id < next_question))]
        await state.client.send_read_acknowledge(bot, max_id=max(ids))
        await state.client.delete_messages(bot, ids)
    except Exception:
        log.debug('Image search chat was not cleared', exc_info=True)


async def _chat_results(bot, query, count):
    """Send `query` to the bot once, wait while it loads, and return the picture messages that reply to it,
    first one first. [] when it has nothing."""
    sent = await state.client.send_message(bot, query, silent=True)
    clock = asyncio.get_running_loop().time
    started = clock()
    found = []
    try:
        while clock() - started < CHAT_SECONDS:
            await asyncio.sleep(CHAT_SETTLE if found else CHAT_POLL)
            messages = await state.client.get_messages(bot, min_id=sent.id, limit=100)
            # only answers to this question: an earlier search may still be sending its albums
            replies = [m for m in messages if not m.out and m.reply_to_msg_id == sent.id]
            photos = sorted((m for m in replies if m.photo), key=lambda m: m.id)
            if photos:
                if len(photos) >= max(count, ALBUM) or len(photos) == len(found):
                    return photos   # the first album is complete
                found = photos
                continue
            if any(NOTHING_FOUND.search(m.raw_text or '') for m in replies):
                break
            if not replies and clock() - started > CHAT_SILENT:
                break
        return found
    finally:
        task = asyncio.ensure_future(_tidy_chat(bot, sent.id))
        _TIDY_TASKS.add(task)
        task.add_done_callback(_TIDY_TASKS.discard)


async def _ask_bot(bot, query, count, inline=False):
    now = asyncio.get_running_loop().time()
    for key in [k for k, (when, _) in _ASKED.items() if now - when > ASKED_SECONDS]:
        del _ASKED[key]
    known = _ASKED.get((bot, query, inline))
    if known and (not known[1] or len(known[1]) >= count):
        return known[1]
    results = []
    try:
        if bot in CHAT_BOTS and count > 1 and not inline and not OPERATORS.search(query):
            results = await _chat_results(bot, query, count)
        else:
            results = list(await asyncio.wait_for(state.client.inline_query(bot, query), BOT_SECONDS) or [])
    finally:
        _ASKED[(bot, query, inline)] = (asyncio.get_running_loop().time(), results)
    return results


def _copyable(item):
    """(media, width, height) that Telegram can send without this server uploading it, or None."""
    raw = getattr(item, 'result', None)
    content = getattr(raw, 'content', None)
    url = str(getattr(content, 'url', '') or '')
    if scrape.is_blocked_url(url) or scrape.is_blocked_url(str(getattr(raw, 'url', '') or '')):
        return None
    photo = getattr(item, 'photo', None)
    if isinstance(photo, types.Photo):
        media, sizes = photo, photo.sizes
    elif url.startswith(('http://', 'https://')) and str(getattr(content, 'mime_type', '')).startswith('image/'):
        media, sizes = types.InputMediaPhotoExternal(url), getattr(content, 'attributes', [])
    else:
        return None
    width, height = max(((getattr(s, 'w', 0), getattr(s, 'h', 0)) for s in sizes), default=(0, 0))
    return media, width, height


async def bot_copies(query, count, bots=IMAGE_BOTS):
    """Up to `count` copyable pictures from the first bot that has any: [(media, width, height, page_url)]."""
    query = ' '.join(query.split())[:120]
    for bot in bots:
        credit, page = BOT_PAGES[bot]
        try:
            results = await _ask_bot(bot, query, count)
        except FloodWaitError:
            raise
        except Exception:
            log.info('%s image search failed', credit, exc_info=True)
            continue
        found = [c for c in map(_copyable, results) if c][:count]
        if found and len(found) >= min(count, len(results)):
            return [(*c, page + urllib.parse.quote_plus(query)) for c in found]
        if results:
            return []   # this bot has pictures that need uploading: bot_picks reuses its answer
    return []


async def _send_copies(ev, copies, captions):
    parsed = [markup.parse(c) for c in captions]
    media = [c[0] for c in copies]
    text, entities = [p for p, _ in parsed], [e for _, e in parsed]
    if len(media) == 1:
        media, text, entities = media[0], text[0], entities[0]
    await state.client.send_file(ev.chat_id, media, caption=text, formatting_entities=entities,
                                 reply_to=ev.reply_to_msg_id, silent=True)


async def bot_picks(query, count, folder, bots=IMAGE_BOTS):
    """Up to `count` pictures from the first bot that has any, in the bot's own order.
    Returns [(path, title, credit, page_url)]."""
    query = ' '.join(query.split())[:120]
    for number, bot in enumerate(bots):
        credit, page = BOT_PAGES[bot]
        page += urllib.parse.quote_plus(query)
        try:
            results = await _ask_bot(bot, query, count)
        except Exception:
            log.info('%s image search failed', credit, exc_info=True)
            continue

        async def one(index, item, number=number):
            try:
                dest = os.path.join(folder, f'image{number}-{index}.jpg')
                return await asyncio.wait_for(_save_item(item, dest), ITEM_SECONDS)
            except Exception:
                log.debug('%s result skipped', credit, exc_info=True)
                return None

        picks, start, limit = [], 0, min(len(results), max(count * 4, 12))
        while start < limit and len(picks) < count:
            stop = min(limit, start + count - len(picks))
            paths = await asyncio.gather(*(one(i, results[i]) for i in range(start, stop)))
            picks += [(path, query, credit, page) for path in paths if path]
            start = stop
        if picks:
            return picks
    return []


async def send_image(ev, title, body, show_source=True, meta=False, fallback=False, bots=IMAGE_BOTS):
    tmp = tempfile.mkdtemp()
    try:
        path = tmp + '/image.jpg'
        copies = await bot_copies(title, 1, bots)
        if copies:
            _, width, height, page_url = copies[0]
            credit = next(label for label, prefix in BOT_PAGES.values() if page_url.startswith(prefix))
            html_text = body + (markup.sources([(credit, page_url)], lead='From ') if show_source else '')
            try:
                await ev.delete()
                await _send_copies(ev, copies, [html_text + (_meta(width, height, page_url) if meta else '')])
                return True
            except FloodWaitError:
                raise
            except Exception:
                log.info('Picture could not be copied; uploading it', exc_info=True)
        picks = await bot_picks(title, 1, tmp, bots)
        if picks:
            path, _, credit, page_url = picks[0]
        else:
            credit, page_url = await asyncio.to_thread(find_image, title, path)
            if not credit and fallback:
                _, credit, page_url = await asyncio.to_thread(thumbnail_fallback, title, path)
        if not credit:
            return False
        path = pictures.photo_ready(path)
        caption_html = body + (markup.sources([(credit, page_url or None)], lead='From ') if show_source else '')
        if meta:
            caption_html += meta_line(path, page_url)
        plain, entities = markup.parse(caption_html)
        await ev.delete()
        await state.client.send_file(ev.chat_id, path, caption=plain, formatting_entities=entities,
                                     reply_to=ev.reply_to_msg_id, force_document=False, silent=True)
        return True
    except Exception:
        log.error('Image could not be sent', exc_info=True, extra={'task': '.img'})
        return False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ================= flexible argument parsing =================

def split_source(text):
    """Extract a source from '(source)' anywhere (e.g. '(google)', '(wiki)')
    or a leading '@bot' token."""
    raw = text or ''
    # 1. Leading @bot token
    m = re.match(r'@(pic|yandex|gmagebot|google)\b\s*(.*)', raw, re.S | re.I)
    if m:
        src = IMAGE_SOURCE_NAMES.get(m[1].lower())
        if src:
            return src, m[2].strip()
    # 2. Bracketed source anywhere in text: (wiki), (google), (bing), ...
    for bm in re.finditer(r'\(\s*@?([A-Za-z0-9._-]+)\s*\)', raw):
        token = bm.group(1).lower()
        src = IMAGE_SOURCE_NAMES.get(token)
        if src:
            cleaned = ' '.join((raw[:bm.start()] + ' ' + raw[bm.end():]).split())
            return src, cleaned
    return None, raw


def _split_bracket_site(text):
    """Extract a bracketed domain like '(example.com)' anywhere in text."""
    raw = text or ''
    for bm in re.finditer(r'\(\s*([A-Za-z0-9.-]+\.[A-Za-z]{2,})\s*\)', raw):
        cand = bm.group(1).strip()
        if scrape.looks_like_site(cand):
            cleaned = ' '.join((raw[:bm.start()] + ' ' + raw[bm.end():]).split())
            return cand, cleaned
    return None, raw


FILE_NAME = re.compile(r'(?i)[\w-]+\.(?:js|ts|py|jpg|jpeg|png|gif)')   # "node.js" is a word, not a website


def split_count(text):
    m = re.fullmatch(r'(\d{1,2})(?:\s+(.+))?', (text or '').strip(), re.S)
    if m and 1 <= int(m.group(1)) <= MAX_ALBUM:
        return int(m.group(1)), (m.group(2) or '').strip()
    return None, text


OPERATORS = re.compile(r'(?:^|\s)(?:-\w|"[^"]+"|(?:site|filetype|before|after):\S)|\sOR\s')
GIF_WORD = re.compile(r'(?i)(?:^|\s)-?gif(?=\s|$)')
_SWITCHED = set()   # settings already turned on since the start
FILTERS = {'safe': ('Safe Search', 'Safe search'), 'noai': ('Block AI Images', 'AI image blocking'),
           'file': ('Send as file (Inline)', 'Send as file')}


OPTION = re.compile(r'(?i)\(\s*(?:(\d{1,2})(\s+hd)?|hd(?:\s+(\d{1,2}))?)\s*\)')


def saved_sources():
    """Keyless sources added with .addsource: {name: website}."""
    return settings.load_cfg().get('sources') or {}


async def addsource_cmd(ev):
    """.addsource name website saves a source; .addsource name off removes it."""
    words = ui.arg_of(ev).lower().split()
    name, target = words if len(words) == 2 else ('', '')
    domain = re.sub(r'^https?://|^www\.|/.*$', '', target)
    valid = re.fullmatch(r'[a-z0-9_-]{2,20}', name) and name not in IMAGE_SOURCE_NAMES and name != 'hd'
    if not valid or not (target == 'off' or re.fullmatch(r'(?:[a-z0-9-]+\.)+[a-z]{2,}', domain)):
        return await ui.say(ev, ui.card('Add a source', ['<code>.addsource name website</code>',
                                                        '<code>.addsource name off</code> removes it']), 8)
    cfg = settings.load_cfg()
    sources = dict(cfg.get('sources') or {})
    if target == 'off':
        sources.pop(name, None)
    else:
        sources[name] = domain
    cfg['sources'] = sources
    settings.save_cfg(cfg)
    await ui.say(ev, ui.card('Source removed' if target == 'off' else 'Source saved',
                             [f'<code>.img cats ({name})</code>']), 8)


def parse_img_args(raw):
    """Parse all flexible forms:
    - `.img (bing) [n] <query>` / `.img <query> (bing)`
    - `.img (google) [n] <query>` / `.img (yandex) <query>`
    - `.img [n] [(source)] <query>`
    - `.img <site> [n] [query]` / `.img (site.com) [n] [query]`
    - `.img <query>`
    Returns (hd, count, forced_source, site_target, query)."""
    raw = (raw or '').translate(str.maketrans('“”„', '"""'))   # phone keyboards type curly quotes
    asked = None
    option = OPTION.search(raw)   # `(3)`, `(hd)` or `(3 hd)` anywhere
    if option:
        asked = int(option[1] or option[3] or 0) or None
        raw = ' '.join((raw[:option.start()] + ' ' + raw[option.end():]).split())
    hd, text = pictures.take_hd(raw)
    hd = hd or bool(option and (option[2] or not option[1]))
    for name, domain in saved_sources().items():
        found = re.search(rf'(?i)\(\s*{re.escape(name)}\s*\)', text)
        if found:
            text = f'{text[:found.start()]} {text[found.end():]}'.split()
            text = ' '.join([*text, f'site:{domain}'])
            break
    hd = hd or bool(re.search(r'(?i)(?:^|\s)filetype:\w', text))   # a file type only survives as a file
    text = text.strip()
    count, forced, site = None, None, None

    # Allow count first: `.img 5 (bing) anime` or `.img 5 sunset`
    c1, rest1 = split_count(text)
    if c1 is not None:
        count, text = c1, rest1

    # Check bracketed source anywhere first (so `(wiki)` works anywhere)
    src, rest_s = split_source(text)
    if src is not None:
        forced, text = src, rest_s
    else:
        bsite, rest_b = _split_bracket_site(text)
        if bsite is not None:
            site, text = bsite, rest_b

    # Check leading site token if no source/site was found in brackets
    if forced is None and site is None:
        head, _, tail = text.partition(' ')
        if head and scrape.looks_like_site(head) and not FILE_NAME.fullmatch(head):
            site, text = head, tail.strip()

    # Check count again after stripping leading source/site: `.img (bing) 3 anime`
    if count is None:
        c2, rest2 = split_count(text)
        if c2 is not None:
            count, text = c2, rest2

    if asked:
        count = min(asked, MAX_ALBUM)

    return hd, count, forced, site, text.strip()


# ================= commands =================

def _title_html(title, url=''):
    safe_title = html.escape(links.visible_text(title), False)
    if url and str(url).lower().startswith(('http://', 'https://')):
        return f'<b><a href="{html.escape(url)}">{safe_title}</a></b>'
    return f'<b>{safe_title}</b>'


async def _as_document(path):
    """A picture uploaded as a plain file, for albums. Telethon loses the 'send as file' flag for pictures in an
    album, and Telegram then refuses the whole album (WEBP counts as a sticker, GIF as an animation)."""
    return types.InputMediaUploadedDocument(
        file=await state.client.upload_file(path), mime_type=utils.get_attributes(path)[1],
        attributes=[types.DocumentAttributeFilename(os.path.basename(path))], force_file=True)


async def _send_from_bots(ev, query, count, hd, bots=IMAGE_BOTS):
    """Send pictures from the inline bots. False when none of them has a usable one."""
    want = max(1, count or 1)
    if not hd:
        try:
            copies = await ui.with_progress(ev, 'Finding image', bot_copies(query, want, bots))
            if copies:
                note = f'<b>Found {len(copies)} of {count}</b>\n' if count and len(copies) < count else ''
                captions = [_title_html(query) + _meta(w, h, url) for _, w, h, url in copies]
                captions[0] = note + captions[0]
                await ev.delete()
                await _send_copies(ev, copies, captions)
                return True
        except FloodWaitError:
            raise
        except Exception:
            log.info('Pictures could not be copied; uploading them', exc_info=True)
    tmp = tempfile.mkdtemp()
    try:
        picks = await ui.with_progress(ev, 'Finding image', bot_picks(query, want, tmp, bots))
        if not picks:
            return False
        note = f'Found {len(picks)} of {count}' if count and len(picks) < count else ''
        await _send_picks(ev, picks, hd, note)
        return True
    except FloodWaitError:
        raise
    except Exception:
        log.warning('Image results could not be sent', exc_info=True)
        return False
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


async def _send_picks(ev, picks, hd, note=''):
    """Send [(path, title, credit, page_url)] as one message or album, then remove the command."""
    prepare = pictures.real_path if hd else pictures.photo_ready
    # converting a large picture takes a while: keep it off the event loop so the bot stays responsive
    def convert():
        ready = []
        for pick in picks:
            try:
                ready.append((prepare(pick[0]), pick))
            except Exception:
                log.warning('Picture skipped: it could not be prepared', exc_info=True)
        return ready

    ready = await asyncio.to_thread(convert)
    if not ready:
        raise pictures.BadPicture('none of the pictures could be prepared')
    files = [path for path, _ in ready]
    picks = [pick for _, pick in ready]
    captions = []
    for path, (_, title, credit, url) in zip(files, picks, strict=True):
        captions.append(_title_html(title) + meta_line(path, url))
    if note:
        captions[0] = f'<b>{html.escape(note, False)}</b>\n' + captions[0]
    parsed = [markup.parse(c) for c in captions]
    if len(files) == 1:
        files, text, entities = files[0], parsed[0][0], parsed[0][1]
    else:
        text, entities = [p for p, _ in parsed], [e for _, e in parsed]

    async def send(as_file):
        media = files
        if as_file and isinstance(files, list):
            media = [await _as_document(path) for path in files]
        await state.client.send_file(ev.chat_id, media, caption=text, formatting_entities=entities,
                                     reply_to=ev.reply_to_msg_id, force_document=as_file, silent=True)
    await ev.delete()   # the command and its progress bar go before the pictures arrive
    try:
        await send(hd)
    except FloodWaitError:
        raise
    except Exception:
        if hd:
            raise
        log.info('Telegram refused the photo; sending it as a file', exc_info=True)
        await send(True)


async def _send_site(ev, target, query, count, hd):
    tmp = tempfile.mkdtemp()
    try:
        if scrape.is_blocked_url(target if '://' in target else 'https://' + target):
            return await ui.say(ev, ui.card('Not supported', ['This image board is not supported']), 8)

        try:
            many = count and count > 1
            if many:
                found = await ui.with_progress(ev, 'Finding image', asyncio.to_thread(scrape.scrape_many, target, query[:120], count))
            else:
                found = [await ui.with_progress(ev, 'Finding image', asyncio.to_thread(scrape.scrape, target, query[:120]))]
        except scrape.ScrapeError as e:
            if e.title in SITE_FAILURES:
                # Try host-indexed copies first, then the image bots — without noisy 'could not be read' spam
                parts = urllib.parse.urlsplit(target if '://' in target else 'https://' + target)
                host = (parts.hostname or '').removeprefix('www.')
                path_words = ' '.join(re.findall(r'[^\W\d_]{3,}', urllib.parse.unquote(parts.path)))
                words = (query or path_words or host.split('.')[0])[:120]
                picks = await ui.with_progress(ev, 'Finding image', asyncio.to_thread(download_ranked, webimages.host_candidates(host, words)[:max((count or 1) * 6, 30)], count or 1, tmp))
                if picks:
                    return await _send_picks(ev, picks, hd, 'Site could not be read: showing search copies')
                if words and await _send_from_bots(ev, words, count, hd):
                    return
                if query:
                    picks = await ui.with_progress(ev, 'Finding image', asyncio.to_thread(top_images, query[:120], count or 1, None, tmp))
                    if picks:
                        return await _send_picks(ev, picks, hd, 'Site could not be read: results from elsewhere')
            return await ui.say(ev, ui.card('No image found', [f'Nothing matched <code>{html.escape(links.visible_text((query or target)[:80]), False)}</code>']), 6)

        picks = []
        for idx, (data, _, page_url, title) in enumerate(found):
            path = os.path.join(tmp, f'site{idx}')
            with open(path, 'wb') as f:
                f.write(data)
            host = links.label_of(page_url) if page_url else 'Source'
            picks.append((path, title, host, page_url))
        await _send_picks(ev, picks, hd)
    except Exception as e:
        log.info('.img failed', exc_info=True)
        await ui.say(ev, ui.card('Failed', [html.escape(links.visible_text(str(e))[:200], False)]), 8)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


async def _send_gifs(ev, query, count):
    """Send animated results one by one (Telegram has no GIF albums). False when there are none."""
    query = ' '.join(query.split())[:120]
    sent = 0
    try:
        results = await ui.with_progress(ev, 'Finding GIF', _ask_bot(IMAGE_BOTS[0], query, count, inline=True))
        for item in results:
            if sent >= count:
                break
            raw = getattr(item, 'result', None)
            content = getattr(raw, 'content', None)
            url = str(getattr(content, 'url', '') or '')
            if scrape.is_blocked_url(url) or scrape.is_blocked_url(str(getattr(raw, 'url', '') or '')):
                continue
            media = getattr(item, 'document', None)
            if not media and getattr(raw, 'type', '') == 'gif' and url.startswith(('http://', 'https://')):
                media = types.InputMediaDocumentExternal(url)
            if not media:
                continue
            text, entities = markup.parse(_title_html(query) + _meta(0, 0, BOT_PAGES[IMAGE_BOTS[0]][1]
                                                                     + urllib.parse.quote_plus(query)))
            try:
                await ev.delete()
                await state.client.send_file(ev.chat_id, media, caption=text, formatting_entities=entities,
                                             reply_to=ev.reply_to_msg_id, silent=True)
                sent += 1
            except FloodWaitError:
                raise
            except Exception:
                log.debug('GIF skipped', exc_info=True)
    except FloodWaitError:
        raise
    except Exception:
        log.info('GIF search failed', exc_info=True)
    return bool(sent)


async def _press(name, on):
    """Press a setting's button, only when it is not already as asked. True when it is now as asked."""
    button_label = FILTERS[name][0]
    bot = IMAGE_BOTS[0]
    sent = await state.client.send_message(bot, '/settings', silent=True)
    done = False
    try:
        for _ in range(CHAT_SILENT):
            await asyncio.sleep(CHAT_POLL)
            for message in await state.client.get_messages(bot, min_id=sent.id, limit=10):
                for button in (b for row in (message.buttons or []) for b in row):
                    if button.text.startswith(button_label):
                        if (' - On' in button.text) != on:
                            await button.click()
                        done = True
                        break
                if done:
                    break
            if done:
                break
    except FloodWaitError:
        raise
    except Exception:
        done = False
        log.info('Search filter could not be changed', exc_info=True)
    finally:
        task = asyncio.ensure_future(_tidy_chat(bot, sent.id))
        _TIDY_TASKS.add(task)
        task.add_done_callback(_TIDY_TASKS.discard)
    _ASKED.clear()
    return done


async def _set_filter(ev, name, on):
    label = FILTERS[name][1]
    done = await _press(name, on)
    lines = [f'{label}: {"on" if on else "off"}', 'It can take up to 5 minutes to apply'] if done else [
        f'{label} could not be changed, try again']
    await ui.say(ev, ui.card('Search filter', lines), 8)


async def img_cmd(ev):
    """.img [(source)] [n] query [hd]: Google, Yandex, Pinterest, Bing, DuckDuckGo, then Wikipedia."""
    switch = re.fullmatch(r'(?i)filter\s+(safe|noai)\s+(on|off)', ui.arg_of(ev))
    if switch:
        return await _set_filter(ev, switch[1].lower(), switch[2].lower() == 'on')
    hd, count, forced, site, query = parse_img_args(ui.arg_of(ev))
    if not query:
        reply = await ev.get_reply_message()
        if reply and reply.raw_text:
            query = ' '.join(reply.raw_text.split())[:120]
    if site:
        return await ui.with_progress(ev, 'Finding image', _send_site(ev, site, query, count, hd))
    if not query:
        return await ui.say(ev, ui.card('Usage', [
            '<code>.img sunset</code>',
            '<code>.img 5 Gojo</code> · up to 10',
            '<code>.img (yandex) sunset</code> · pick a source',
            '<code>.img (wikipedia) Eiffel Tower hd</code> · original file',
            '<code>.img example.com 3 cats</code> · from a site',
        ]), 8)
    label = 'Finding GIF' if forced is None and GIF_WORD.search(query) else 'Finding image'
    await ui.with_progress(ev, label, _find_and_send(ev, query, count, hd, forced))


async def _find_and_send(ev, query, count, hd, forced):
    if forced is None and GIF_WORD.search(query):
        if await _send_gifs(ev, query, count or 1):
            return
        return await ui.say(ev, ui.card('No GIF found', ['Try different words']), 6)
    plain = not OPERATORS.search(query)   # site:reddit.com and the like must reach the search untouched
    if forced is None and not plain:   # only this bot understands the operators: no other source is tried
        if re.search(r'(?i)(?:^|\s)filetype:\w', query) and 'file' not in _SWITCHED and await _press('file', True):
            _SWITCHED.add('file')
        if await _send_from_bots(ev, query, count, hd, IMAGE_BOTS[:1]):
            return
        return await ui.say(ev, ui.card('No image found', ['Try fewer or different words']), 6)
    bot = {'Google': 'gmagebot', 'Yandex': 'pic'}.get(forced[0]) if forced else None
    if bot or forced is None:
        order = (bot, *(b for b in IMAGE_BOTS if b != bot)) if bot else IMAGE_BOTS
        if await _send_from_bots(ev, query, count, hd, order):
            return
        forced = None   # neither bot had it: search the web
    tmp = tempfile.mkdtemp()

    def search_with(only):
        picks = top_images(query[:120], count, only, tmp) if count and count > 1 else []
        if not picks:
            path = os.path.join(tmp, 'img.jpg')
            title, credit, page_url = lookup_image(query[:120], path, only) if only else find_one(query[:120], path)
            if title:
                picks = [(path, title, credit, page_url)]
        return picks

    try:
        picks = await ui.with_progress(ev, 'Finding image', asyncio.to_thread(search_with, forced))
        if not picks:
            return await ui.say(ev, ui.card('No image found', [f'Nothing matched <code>{html.escape(links.visible_text(query[:80]), False)}</code>']), 6)
        note = f'Found {len(picks)} of {count}' if count and len(picks) < count else ''
        await _send_picks(ev, picks, hd, note)
    except Exception as e:
        log.info('.img failed', exc_info=True)
        await ui.say(ev, ui.card('Failed', [html.escape(links.visible_text(str(e))[:200], False)]), 8)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


async def source_cmd(ev):
    lines = ['Auto: Google, Yandex, Pinterest, Bing, DuckDuckGo, Wikipedia']
    for label, _, aliases in IMAGE_SOURCES:
        lines.append(f'✦ {html.escape(label, False)} · <code>.img ({aliases[0]})</code>')
    lines += [f'✦ {html.escape(domain, False)} · <code>.img ({name})</code>' for name, domain in saved_sources().items()]
    await ui.say(ev, ui.card('Image sources', lines), 45)


COMMANDS = [
    Command(('img',), img_cmd, '.img [(source)] [n] query [hd]', 'image search', 'Utilities',
            guide='.img 5 Gojo  ·  .img (bing) 4 minimal wallpaper'),
    Command(('addsource',), addsource_cmd, '.addsource name website', 'add a keyless image source', 'Utilities', anon=False),
    Command(('sources',), source_cmd, '.sources', 'image sources', 'Utilities'),
]
