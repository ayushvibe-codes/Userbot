"""Speed fixes and .img fallbacks: unpaced upload pieces, quick failure on dead links, and thumbnails when blocked."""
import asyncio
import io
import re
import time
import urllib.error
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from bot.core import pacing, ui
from bot.web import download, images, net, pictures, scrape, webimages


def _png(size=(300, 300)):
    buf = io.BytesIO()
    Image.new('RGB', size, 'navy').save(buf, 'PNG')
    return buf.getvalue()


def _ev(text):
    return SimpleNamespace(chat_id=7, raw_text=text, pattern_match=re.match(r'(?is)^\.img(?:\s+(.*))?$', text),
                           reply_to_msg_id=None, get_reply_message=AsyncMock(return_value=None),
                           edit=AsyncMock(), delete=AsyncMock())


@pytest.fixture
def quiet_ui(monkeypatch):
    shown = []

    async def run_now(ev, label, work):
        return await work

    async def say(ev, text, *a, **k):
        shown.append(text)
    monkeypatch.setattr(ui, 'with_progress', run_now)
    monkeypatch.setattr(ui, 'say', say)
    return shown


def test_upload_pieces_are_not_paced(isolated_config, monkeypatch):
    from telethon import TelegramClient
    from telethon.sessions import StringSession

    class SaveFilePartRequest:
        pass

    async def fake_call(self, request, *args, **kwargs):
        return None
    monkeypatch.setattr(TelegramClient, '__call__', fake_call)
    isolated_config.CONFIG['flwait'] = 1
    client = pacing.PacedClient(StringSession(), 1, 'x')

    async def run():
        for _ in range(8):
            await client(SaveFilePartRequest())
    started = time.monotonic()
    asyncio.run(run())
    assert time.monotonic() - started < 0.5


@pytest.mark.parametrize('error', [TimeoutError('timed out'), urllib.error.HTTPError('u', 404, 'no', None, None)])
def test_a_dead_link_is_tried_once_so_the_thumbnail_comes_quickly(monkeypatch, error):
    calls = []

    def fetch(url, **kw):
        calls.append(url)
        raise error
    monkeypatch.setattr(net, 'fetch_image', fetch)
    with pytest.raises(type(error)):
        download._fetch_raw('https://img.example/a.jpg', referer='https://page.example/')
    assert len(calls) == 1


def test_a_refusal_is_retried_with_another_referer(monkeypatch):
    calls = []

    def fetch(url, **kw):
        calls.append(kw['headers'])
        if len(calls) == 1:
            raise urllib.error.HTTPError(url, 403, 'Forbidden', None, None)
        return b'ok'
    monkeypatch.setattr(net, 'fetch_image', fetch)
    assert download._fetch_raw('https://img.example/a.jpg', referer='https://page.example/') == b'ok'
    assert len(calls) == 2


def test_huge_pictures_are_refused_to_protect_ram(monkeypatch):
    monkeypatch.setattr(pictures, 'MAX_PIXELS', 50_000)
    with pytest.raises(pictures.BadPicture, match='too large'):
        pictures.check_usable(_png((300, 300)))


def test_search_does_not_wait_for_a_slow_engine_once_it_has_plenty(monkeypatch):
    monkeypatch.setattr(webimages, 'GRACE_SECONDS', 0.1)

    def fast(q):
        return [{'title': 'fox', 'url': f'https://img.example/{n}.jpg', 'thumb': '', 'page': ''} for n in range(20)]

    def slow(q):
        time.sleep(3)
        return []
    monkeypatch.setattr(webimages, 'ENGINES', (('Fast', fast), ('Slow', slow)))
    started = time.monotonic()
    assert webimages._web_round('fox', 'fox')
    assert time.monotonic() - started < 1.5


def test_when_nothing_can_be_scraped_the_thumbnail_is_sent(fake_client, monkeypatch, quiet_ui):
    monkeypatch.setattr(images, 'gather_candidates', lambda q, only=None, want=3: [])
    asked = []

    def fetch(url, **kw):
        asked.append(url)
        return _png()
    monkeypatch.setattr(net, 'fetch_image', fetch)
    asyncio.run(images.img_cmd(_ev('.img red fox')))
    assert asked[0].startswith('https://tse1.mm.bing.net/th?')
    assert len(fake_client.files) == 1 and 'Source: 300x300' in fake_client.files[0].kwargs['caption']


def test_a_source_the_person_named_is_not_swapped_for_another(tmp_path, monkeypatch):
    monkeypatch.setattr(images, 'thumbnail_fallback', lambda *a: pytest.fail('fallback used'))
    assert images.find_one('x', str(tmp_path / 'a'), ('Bing', lambda q, d: None))[0] is None


def test_a_blocked_site_falls_back_to_copies_of_its_pictures(fake_client, monkeypatch, quiet_ui):
    def blocked(target, query):
        raise scrape.ScrapeError('Could not open shop.example: HTTP 403', 'Site blocked the request')
    monkeypatch.setattr(scrape, 'scrape', blocked)
    monkeypatch.setattr(webimages, 'host_candidates', lambda host, words: [
        (0.9, 'Lamp', host, ['https://shop.example/blocked.jpg', 'https://thumb.example/lamp.jpg'],
         'https://shop.example/lamp')])

    def fetch(url, **kw):
        if 'shop.example' in url:
            raise urllib.error.HTTPError(url, 403, 'Forbidden', None, None)
        return _png()
    monkeypatch.setattr(net, 'fetch_image', fetch)
    asyncio.run(images.img_cmd(_ev('.img shop.example lamp')))
    assert len(fake_client.files) == 1
    assert 'search copies' in fake_client.files[0].kwargs['caption']
    assert not quiet_ui                          # no error card


def test_an_invalid_or_private_address_never_falls_back(fake_client, monkeypatch, quiet_ui):
    def refused(target, query):
        raise scrape.ScrapeError('That address is on a private network, which is not allowed', 'Invalid URL')
    monkeypatch.setattr(scrape, 'scrape', refused)
    monkeypatch.setattr(webimages, 'host_candidates', lambda *a: pytest.fail('fallback used'))
    asyncio.run(images.img_cmd(_ev('.img router.example admin')))
    assert quiet_ui and not fake_client.files


def test_a_photo_telegram_refuses_is_sent_again_as_a_file(fake_client, monkeypatch, tmp_path):
    path = tmp_path / 'a.png'
    path.write_bytes(_png())
    tries = []

    async def send_file(chat, file, **kw):
        tries.append(kw['force_document'])
        if not kw['force_document']:
            raise ValueError('PHOTO_INVALID_DIMENSIONS')
    monkeypatch.setattr(fake_client, 'send_file', send_file)
    ev = _ev('.img x')
    asyncio.run(images._send_picks(ev, [(str(path), 'T', 'C', '')], False))
    assert tries == [False, True]
    ev.delete.assert_awaited_once()


def test_browser_headers_include_referer_and_age_cookies():
    hdrs = net.browser_headers('https://xhamster.com/videos/example')
    assert 'Chrome/' in hdrs['User-Agent']
    assert 'en-US' in hdrs['Accept-Language']
    assert hdrs['Referer'] == 'https://xhamster.com/'
    assert 'age_verified=1' in hdrs['Cookie']
    assert 'accessAgeDisclaimerPH=1' in hdrs['Cookie']
    assert 'hasVisited=1' in hdrs['Cookie']


def test_web_get_falls_back_to_cffi_on_403_and_challenge(monkeypatch):
    def blocked(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 403, 'Forbidden', None, None)

    monkeypatch.setattr(net.urllib.request, 'urlopen', blocked)
    monkeypatch.setattr(net, 'cffi_get', lambda url, **kw: (b'<html>real page</html>', {}, url, 200))
    assert net.web_get('https://restricted.example/') == b'<html>real page</html>'

    class _ChallengeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(net.urllib.request, 'urlopen',
                        lambda req, timeout=None: _ChallengeResp(b'<html>Just a moment... cf_chl_opt</html>'))
    assert net.web_get('https://restricted.example/') == b'<html>real page</html>'


def test_jsonld_thumbnail_is_extracted_by_read_page():
    html_page = (
        b'<html><head><script type="application/ld+json">'
        b'{"@type":"VideoObject","thumbnailUrl":"https://cdn.example/video-thumb.jpg"}'
        b'</script></head><body></body></html>'
    )
    parsed = scrape.read_page(html_page, 'https://example.com/watch/1')
    assert parsed['pictures'][0][0] == 'https://cdn.example/video-thumb.jpg'


def test_a_named_source_does_not_fall_back_to_pic(fake_client, monkeypatch, quiet_ui):
    monkeypatch.setitem(images.CANDIDATES, 'Wikipedia', lambda q: [])
    monkeypatch.setitem(images.IMAGE_SOURCE_NAMES, 'wiki', ('Wikipedia', lambda q, d: None))

    async def inline(*a, **k):
        pytest.fail('@pic used for a named source')
    monkeypatch.setattr(images, '_send_from_bots', inline)
    asyncio.run(images.img_cmd(_ev('.img (wiki) nothing here')))
    assert not fake_client.files


def test_image_boards_are_never_downloaded_from(tmp_path, monkeypatch):
    monkeypatch.setattr(net, 'fetch_image', lambda *a, **k: pytest.fail('fetched'))
    assert not images.save_first_ok(['https://api.rule34.xxx/a.jpg'], str(tmp_path / 'a'))
    with pytest.raises(scrape.ScrapeError):
        scrape.check_url('gelbooru.com/index.php')


def test_a_file_name_is_searched_not_scraped():
    assert images.parse_img_args('node.js logo')[3:] == (None, 'node.js logo')
