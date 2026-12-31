"""Pictures keep their original bytes: .img and .gen never re-encode them, and they upload as files."""
import io
import os

import pytest
from PIL import Image

from bot.web import download, images, net, pictures, scrape


def _noisy_png(size=160):
    """A PNG full of detail. A lossy re-encode would change every byte, so a match proves nothing was re-encoded."""
    img = Image.frombytes('RGB', (size, size), os.urandom(size * size * 3))
    buf = io.BytesIO()
    img.save(buf, 'PNG')
    return buf.getvalue()


def test_save_image_keeps_the_downloaded_bytes_exactly(tmp_path, monkeypatch):
    original = _noisy_png()
    monkeypatch.setattr(net, 'fetch_image', lambda url, **kw: original)
    dest = str(tmp_path / 'img.jpg')
    download.save_image('https://x/a.png', dest)
    assert open(dest, 'rb').read() == original


def test_real_path_gives_the_real_extension_and_keeps_the_bytes(tmp_path):
    original = _noisy_png()
    path = tmp_path / 'img.jpg'          # wrong extension on purpose
    path.write_bytes(original)
    new = pictures.real_path(str(path))
    assert new.endswith('.png')
    assert open(new, 'rb').read() == original


def test_not_a_picture_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(net, 'fetch_image', lambda url, **kw: b'<html>blocked</html>')
    with pytest.raises(pictures.BadPicture):
        download.save_image('https://x/a.png', str(tmp_path / 'img.jpg'))


def test_unsupported_picture_format_is_refused():
    buf = io.BytesIO()
    Image.new('RGB', (4, 4)).save(buf, 'TIFF')
    with pytest.raises(pictures.BadPicture):
        pictures.image_ext(buf.getvalue())


class _Event:
    """Just enough of a Telethon message for .img to reply and delete."""

    def __init__(self, text):
        self.text, self.chat_id, self.reply_to_msg_id, self.deleted = text, 1, None, False
        self.pattern_match = None

    async def get_reply_message(self):
        return None

    async def edit(self, *args, **kwargs):
        return None

    async def delete(self):
        self.deleted = True


# ---- targeted scraping: .img <site> ----

def _open_public(monkeypatch):
    monkeypatch.setattr(scrape, '_public_only', lambda host, port: None)


def test_private_and_local_addresses_are_refused(monkeypatch):
    import socket
    monkeypatch.setattr(socket, 'getaddrinfo', lambda host, port, **kw: [(2, 1, 6, '', ('127.0.0.1', 0))])
    with pytest.raises(scrape.ScrapeError) as e:
        scrape.check_url('http://localhost/admin')
    assert e.value.title == 'Invalid URL'


def test_metadata_address_is_refused(monkeypatch):
    import socket
    monkeypatch.setattr(socket, 'getaddrinfo', lambda host, port, **kw: [(2, 1, 6, '', ('169.254.169.254', 0))])
    with pytest.raises(scrape.ScrapeError):
        scrape.check_url('http://metadata.example/latest')


def test_non_web_scheme_is_refused():
    with pytest.raises(scrape.ScrapeError) as e:
        scrape.check_url('ftp://example.com/pics')
    assert e.value.title == 'Invalid URL'


def test_site_picture_is_found_by_query_and_kept_exact(monkeypatch):
    original = _noisy_png()
    page = (b'<html><head><meta property="og:image" content="/cover.png"></head><body>'
            b'<img src="/img/sunset-beach.png" alt="Sunset over the beach">'
            b'<img src="/img/logo.png" alt="Logo"></body></html>')
    _open_public(monkeypatch)

    def fake_fetch(url, limit, referer=None):
        if url.endswith('.png'):
            return original, 'image/png', url
        return page, 'text/html; charset=utf-8', 'https://site.example/'
    monkeypatch.setattr(scrape, 'fetch', fake_fetch)
    data, picture_url, page_url, title = scrape.scrape('site.example', 'sunset')
    assert data == original
    assert picture_url == 'https://site.example/img/sunset-beach.png'
    assert page_url == 'https://site.example/'


def test_no_query_prefers_the_page_cover_image(monkeypatch):
    original = _noisy_png()
    page = (b'<html><head><meta name="twitter:image" content="https://cdn.example/cover.png"></head>'
            b'<body><img src="https://cdn.example/other.png"></body></html>')
    _open_public(monkeypatch)
    seen = []

    def fake_fetch(url, limit, referer=None):
        seen.append(url)
        return (original, 'image/png', url) if url.endswith('.png') else (page, 'text/html', 'https://site.example/')
    monkeypatch.setattr(scrape, 'fetch', fake_fetch)
    scrape.scrape('site.example', '')
    assert seen[1] == 'https://cdn.example/other.png'   # page pictures rank above share banners


def test_query_with_no_matching_picture_says_so(monkeypatch):
    _open_public(monkeypatch)

    def fake(url, limit, referer=None):
        if '?' in url:   # the site's own search pages are not there
            raise scrape.ScrapeError('not found')
        return b'<html><img src="/a.png" alt="cats"></html>', 'text/html', 'https://site.example/'
    monkeypatch.setattr(scrape, 'fetch', fake)
    with pytest.raises(scrape.ScrapeError, match='matched'):
        scrape.scrape('site.example', 'volcano')


def test_blocked_site_gives_a_clear_reason(monkeypatch):
    import urllib.error
    _open_public(monkeypatch)

    class Refused:
        def open(self, req, timeout=None):
            raise urllib.error.HTTPError(req.full_url, 403, 'Forbidden', None, None)
    monkeypatch.setattr(scrape, '_OPENER', Refused())
    with pytest.raises(scrape.ScrapeError) as e:
        scrape.scrape('site.example', 'cats')
    assert e.value.title == 'Site blocked the request'
    assert 'blocked' in str(e.value) or '403' in str(e.value)


def test_a_bad_picture_on_the_page_falls_back_to_the_next(monkeypatch):
    good = _noisy_png()
    page = b'<html><img src="/broken.png" alt="cat"><img src="/good.png" alt="cat"></html>'
    _open_public(monkeypatch)

    def fake_fetch(url, limit, referer=None):
        if 'broken' in url:
            return b'not a picture at all', 'image/png', url
        if 'good' in url:
            return good, 'image/png', url
        return page, 'text/html', 'https://site.example/'
    monkeypatch.setattr(scrape, 'fetch', fake_fetch)
    data, picture_url, _, _ = scrape.scrape('site.example', 'cat')
    assert data == good and picture_url.endswith('/good.png')
