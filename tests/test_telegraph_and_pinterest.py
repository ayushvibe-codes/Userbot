""".tgt uploads replied media to Telegraph; .img reads pictures from pages and pins (Pinterest) at original size."""
import asyncio
import io
from types import SimpleNamespace

import pytest
from PIL import Image

from bot.core import ui
from bot.web import images, scrape, telegraph


def _png(size=(200, 200), colour='teal'):
    buf = io.BytesIO()
    Image.new('RGB', size, colour).save(buf, 'PNG')
    return buf.getvalue()


class _Resp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


# ---- .tgt ----

def test_permanent_upload_never_falls_back_to_litterbox(monkeypatch):
    calls = []

    def refused(url, *args, **kwargs):
        calls.append(url)
        raise OSError('down')
    monkeypatch.setattr(telegraph, '_post_multipart', refused)
    with pytest.raises(ValueError, match='Catbox: down'):
        telegraph.upload_catbox(b'data', 'media.jpg', 'image/jpeg', False)
    assert calls == [telegraph.CATBOX_URL]


def test_webp_sticker_is_converted_to_jpeg_for_telegraph():
    buf = io.BytesIO()
    Image.new('RGB', (64, 64), 'orange').save(buf, 'WEBP')
    data, mime = telegraph.ready(buf.getvalue(), 'image/webp')
    assert mime == 'image/jpeg' and data[:2] == b'\xff\xd8'


def test_png_within_limit_is_sent_as_it_is():
    png = _png()
    assert telegraph.ready(png, 'image/png') == (png, 'image/png')


def test_large_video_and_gif_are_kept_as_they_are():
    for data, mime in ((b'\x00\x00\x00\x18ftypmp42', 'video/mp4'), (b'GIF89a', 'image/gif')):
        big = data + b'\x00' * telegraph.MAX_BYTES
        assert telegraph.ready(big, mime) == (big, mime)


class _Msg:
    def __init__(self, photo=False, mime=None, size=100):
        self.photo = photo
        self.document = SimpleNamespace(mime_type=mime) if mime else None
        self.media = True
        self.raw_text, self.entities = '', []
        self.file = SimpleNamespace(size=size)


class _Ev:
    chat_id = 1
    reply_to_msg_id = None

    def __init__(self, reply):
        self.reply, self.deleted, self.shown = reply, False, []

    async def get_reply_message(self):
        return self.reply

    async def edit(self, text, **kwargs):
        self.shown.append(text)

    async def delete(self):
        self.deleted = True


def test_tgt_replies_with_the_link(fake_client, monkeypatch):
    png = _png()

    async def download(message, file):
        return png
    fake_client.download_media = download
    monkeypatch.setattr(telegraph, 'upload_catbox', lambda *args: ('https://files.catbox.moe/xyz.png', 'Catbox'))
    pages = []
    monkeypatch.setattr(telegraph, 'create_page',
                        lambda title, nodes: pages.append(nodes) or 'https://telegra.ph/page-12-29')
    ev = _Ev(_Msg(photo=True))
    asyncio.run(telegraph.tgt_cmd(ev))
    shown = ' '.join([*ev.shown, *(m.text for m in fake_client.sent)])
    assert 'Open on Telegraph' in shown
    assert 'telegra.ph' not in shown   # the address is the link target only, never the visible text
    assert pages[0][0]['children'][0]['attrs']['src'] == 'https://files.catbox.moe/xyz.png'


def test_tgt_without_media_shows_usage(fake_client):
    ev = _Ev(None)
    asyncio.run(telegraph.tgt_cmd(ev))
    assert any('Reply to a message' in s for s in ev.shown)


def test_tgt_refuses_unsupported_types(fake_client):
    ev = _Ev(_Msg(mime='application/zip'))
    asyncio.run(telegraph.tgt_cmd(ev))
    assert any('cannot go to Telegraph' in s for s in ev.shown)


def test_telegraph_is_an_alias_of_tgt():
    from bot.commands import registry
    assert registry.find('telegraph') is registry.find('tgt')


# ---- Pinterest and JavaScript pages ----

def test_pinterest_pin_is_upgraded_to_its_original_size():
    assert scrape.pin_urls('https://i.pinimg.com/736x/ab/cd/ef.jpg') == (
        'https://i.pinimg.com/originals/ab/cd/ef.jpg', 'https://i.pinimg.com/736x/ab/cd/ef.jpg')
    assert scrape.pin_urls('https://i.pinimg.com/originals/ab/cd/ef.jpg') == ('https://i.pinimg.com/originals/ab/cd/ef.jpg',
                                                                         'https://i.pinimg.com/736x/ab/cd/ef.jpg')
    assert scrape.pin_urls('https://example.com/a.jpg') == ('https://example.com/a.jpg',)


def test_pinterest_search_uses_the_search_page_for_a_query():
    assert scrape.search_url('www.pinterest.com', '/', 'cats').startswith('https://www.pinterest.com/search/pins/?q=cats')
    assert scrape.search_url('pinterest.com', '/someone/board/', 'cats') is None   # a board: its own pins
    assert scrape.search_url('example.com', '/', 'cats') is None


def test_pins_are_found_in_javascript_data_and_avatars_are_skipped():
    html = (b'<html><script>window.__PWS__={"pins":[{"images":{"orig":{"url":"https:\\/\\/i.pinimg.com\\/736x\\/11\\/22\\/a.jpg"}}},'
            b'{"url":"https://i.pinimg.com/75x75/99/88/avatar.jpg"}]}</script></html>')
    found = [url for url, _ in scrape.read_page(html, 'https://www.pinterest.com/search/pins/?q=cats')['pictures']]
    assert 'https://i.pinimg.com/736x/11/22/a.jpg' in found
    assert not any('75x75' in url for url in found)


def test_pinterest_search_results_are_not_filtered_by_words(monkeypatch):
    original = _png()
    monkeypatch.setattr(scrape, '_public_only', lambda host, port: None)   # no DNS in tests
    page = b'<html><script>{"u":"https:\\/\\/i.pinimg.com\\/236x\\/aa\\/bb\\/c1.jpg"}</script></html>'
    monkeypatch.setattr(scrape, '_open', lambda target, query: (
        page, 'text/html', 'https://www.pinterest.com/search/pins/?q=cats', 'www.pinterest.com', True))

    def fake_fetch(url, limit, referer=None):
        return original, 'image/png', url
    monkeypatch.setattr(scrape, 'fetch', fake_fetch)
    pictures = scrape.scrape_many('pinterest.com', 'cats', 1)
    assert pictures[0][0] == original
    assert 'originals/aa/bb/c1.jpg' in pictures[0][1]    # the original size was tried first


def test_site_album_sends_several_files_in_one_message(fake_client, monkeypatch, no_delays):
    pics = [_png(colour=c) for c in ('red', 'green', 'blue')]

    def fake_many(target, query, count):
        return [(pics[n], f'https://img.example/{n}.png', 'https://example.com/', f'Title {n}') for n in range(3)]
    monkeypatch.setattr(scrape, 'scrape_many', fake_many)
    monkeypatch.setattr(ui, 'arg_of', lambda e: '3 example.com cats')
    ev = _Ev(None)
    asyncio.run(images.img_cmd(ev))
    assert len(fake_client.files) == 1
    sent = fake_client.files[0]
    assert len(sent.file) == 3 and sent.kwargs.get('force_document') is False
    assert ev.deleted


# ---- more picture discovery ----

def test_lazy_loaded_and_background_pictures_are_found():
    page = (b'<html><body>'
            b'<img data-lazy-src="/lazy/cat.jpg" alt="cat">'
            b'<div style="background-image: url(\'/bg/sky.png\')"></div>'
            b'<picture><source srcset="/s/small.webp 1x, /s/large.webp 2x"></picture>'
            b'</body></html>')
    urls = [u for u, _ in scrape.read_page(page, 'https://site.example/gallery/')['pictures']]
    assert 'https://site.example/lazy/cat.jpg' in urls
    assert 'https://site.example/bg/sky.png' in urls
    assert 'https://site.example/s/large.webp' in urls   # the largest srcset entry


def test_base_tag_and_junk_are_handled():
    page = (b'<html><head><base href="https://cdn.example/imgs/"></head><body>'
            b'<img src="pic.jpg" alt="a"><img src="site-logo.png" alt="logo">'
            b'</body></html>')
    urls = [u for u, _ in scrape.read_page(page, 'https://site.example/')['pictures']]
    assert 'https://cdn.example/imgs/pic.jpg' in urls
    assert not any('logo' in u for u in urls)


def test_homepage_without_a_match_falls_back_to_the_site_search(monkeypatch):
    original = _png()
    monkeypatch.setattr(scrape, '_public_only', lambda host, port: None)
    home = b'<html><title>Acme</title><img src="/x9f2.png" alt="product"></html>'
    results = (b'<html><img src="/results/volcano-eruption.png" alt="volcano eruption"></html>')

    def fake(url, limit, referer=None):
        if url.endswith('/search?q=volcano'):
            return results, 'text/html', url
        if 'volcano-eruption' in url or url.endswith('.png'):
            return original, 'image/png', url
        if '?' in url:
            raise scrape.ScrapeError('not found')
        return home, 'text/html', 'https://acme.example/'
    monkeypatch.setattr(scrape, 'fetch', fake)
    data, picture_url, page_url, title = scrape.scrape('acme.example', 'volcano')
    assert data == original and 'volcano-eruption' in picture_url


def test_pictures_are_requested_with_the_page_as_referer(monkeypatch):
    seen = {}
    monkeypatch.setattr(scrape, '_public_only', lambda host, port: None)

    def fake(url, limit, referer=None):
        if url.endswith('.png'):
            seen['referer'] = referer
            return _png(), 'image/png', url
        return b'<html><img src="/a.png"></html>', 'text/html', 'https://site.example/page'
    monkeypatch.setattr(scrape, 'fetch', fake)
    scrape.scrape('site.example/page', '')
    assert seen['referer'] == 'https://site.example/page'


def test_wordpress_thumbnail_is_upgraded_to_the_full_size():
    assert scrape.pin_urls('https://blog.example/wp-content/up/photo-300x200.jpg?x=1') == (
        'https://blog.example/wp-content/up/photo.jpg?x=1', 'https://blog.example/wp-content/up/photo-300x200.jpg?x=1')
    assert scrape.pin_urls('https://blog.example/photo.jpg') == ('https://blog.example/photo.jpg',)


# ---- the picture itself, never a share link; sources; next pages; Telegraph's real file type ----

def test_share_and_social_links_are_never_candidates():
    page = (b'<html><body>'
            b'<a href="https://www.facebook.com/sharer/sharer.php?u=x&picture=https://i.pinimg.com/736x/a/b/c.jpg">f</a>'
            b'<a href="https://www.pinterest.com/pin/123/?image=photo.jpg">pin</a>'
            b'<img src="https://cdn.example/real.jpg" alt="real">'
            b'</body></html>')
    urls = [u for u, _ in scrape.read_page(page, 'https://site.example/')['pictures']]
    assert urls == ['https://cdn.example/real.jpg']
    assert scrape.is_share_link('https://www.facebook.com/sharer/sharer.php?u=x')
    assert not scrape.is_share_link('https://cdn.example/photo.jpg')


def test_pinterest_search_keeps_only_its_picture_hosts(monkeypatch):
    page = (b'<html><script>{"a":"https:\\/\\/i.pinimg.com\\/736x\\/11\\/22\\/a.jpg",'
            b'"b":"https:\\/\\/www.facebook.com\\/sharer\\/sharer.php?u=https%3A%2F%2Fi.pinimg.com%2F.jpg"}</script></html>')
    picks = scrape._page_picks(page, 'https://www.pinterest.com/search/pins/?q=cats', 'cats', True, 'pinterest.com')
    assert [urls[0] for urls, _ in picks] == ['https://i.pinimg.com/originals/11/22/a.jpg']


def test_a_figure_caption_helps_match_the_query():
    page = (b'<html><body><figure><img src="/p/x7.jpg" alt="">'
            b'<figcaption>A red fox in the snow</figcaption></figure>'
            b'<figure><img src="/p/y8.jpg" alt=""><figcaption>Office desk</figcaption></figure></body></html>')
    picks = scrape._page_picks(page, 'https://site.example/', 'red fox', False, 'site.example')
    assert picks[0][0][0].endswith('/p/x7.jpg')


def test_the_same_picture_at_two_sizes_is_listed_once():
    page = b'<html><img src="/a/photo-300x200.jpg"><img src="/a/photo.jpg"><img src="/a/other.jpg"></html>'
    urls = [u for u, _ in scrape.read_page(page, 'https://site.example/')['pictures']]
    assert len(urls) == 2


def test_the_next_page_fills_a_count_the_first_page_could_not(monkeypatch):
    original = _png()
    monkeypatch.setattr(scrape, '_public_only', lambda host, port: None)
    pages = {
        'https://site.example/search?q=cat': b'<html><img src="/c1.jpg" alt="cat one"><link rel="next" href="/page2">'
                                            b'</html>',
        'https://site.example/page2': b'<html><img src="/c2.jpg" alt="cat two"></html>',
    }

    def fake(url, limit, referer=None):
        if url.endswith('.jpg'):
            return original, 'image/jpeg', url
        if url in pages:
            return pages[url], 'text/html', url
        raise scrape.ScrapeError('not found')
    monkeypatch.setattr(scrape, 'fetch', fake)
    monkeypatch.setattr(scrape, '_open', lambda target, query: (
        pages['https://site.example/search?q=cat'], 'text/html', 'https://site.example/search?q=cat',
        'site.example', True))
    found = scrape.scrape_many('site.example', 'cat', 2)
    assert len(found) == 2


def test_telegraph_uses_the_real_file_type_not_the_label():
    buf = io.BytesIO()
    Image.new('RGB', (50, 50), 'red').save(buf, 'PNG')
    from bot.web import telegraph
    data, mime = telegraph.ready(buf.getvalue(), 'image/jpeg')   # labelled JPEG but really PNG
    assert mime == 'image/png' and data == buf.getvalue()
    assert telegraph.sniff(b'GIF89a' + b'\x00' * 10) == 'image/gif'
    assert telegraph.sniff(b'\x00\x00\x00\x18ftypmp42') == 'video/mp4'


# ---- AVIF and HEIC are not MP4; the page gets a file it can show ----
def _avif():
    return b'\x00\x00\x00\x1cftypavif\x00\x00\x00\x00avifmif1miaf' + b'\x00' * 64


def test_avif_and_heic_are_not_mistaken_for_mp4():
    assert telegraph.sniff(_avif()) == 'image/avif'
    assert telegraph.sniff(b'\x00\x00\x00\x18ftypheic' + b'\x00' * 20) == 'image/heic'


def test_real_avif_picture_is_converted_to_jpeg_not_sent_as_mp4():
    from PIL import Image
    buf = io.BytesIO()
    Image.new('RGB', (64, 64), (200, 30, 30)).save(buf, 'AVIF')
    data, mime = telegraph.ready(buf.getvalue(), 'video/mp4')   # the label Telegram gave was wrong
    assert mime == 'image/jpeg' and telegraph.sniff(data) == 'image/jpeg'


# ---- .img: attribution is an italic spoiler, links are text, and a page is never taken for a picture ----
def test_source_line_is_italic_and_spoilered_with_a_clickable_domain():
    from telethon import types
    from bot.core import markup
    plain, entities = markup.parse('Caption' + markup.sources([('pinterest.com', 'https://www.pinterest.com/pin/1/')], lead='From '))
    assert plain.endswith('From Pinterest')
    kinds = {type(e) for e in entities}
    assert types.MessageEntityItalic in kinds and types.MessageEntitySpoiler in kinds
    assert any(isinstance(e, types.MessageEntityTextUrl) and e.url == 'https://www.pinterest.com/pin/1/' for e in entities)
    assert 'https://' not in plain and 'www.' not in plain


def test_avif_picture_is_accepted_for_img():
    from PIL import Image
    from bot.web import pictures
    buf = io.BytesIO()
    Image.new('RGB', (200, 200)).save(buf, 'AVIF')
    assert pictures.image_ext(buf.getvalue()) == '.avif'
    pictures.check_usable(buf.getvalue())


def test_web_page_answered_for_a_picture_is_skipped(monkeypatch):
    from bot.web import scrape
    monkeypatch.setattr(scrape, 'check_url', lambda url: url)
    monkeypatch.setattr(scrape, 'fetch', lambda url, limit, referer=None: (b'<html>blocked</html>', 'text/html; charset=utf-8', url))
    with pytest.raises(scrape.ScrapeError, match='not a picture'):
        scrape._fetch_first(['https://img.example/photo.jpg'])


