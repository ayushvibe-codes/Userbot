""".img n thing: n pictures from a search, ranked across sources, sent together in one message as files."""
import asyncio
import io

from PIL import Image

from bot.core import ui
from bot.web import images, net, webimages


def _png(colour):
    buf = io.BytesIO()
    Image.new('RGB', (200, 200), colour).save(buf, 'PNG')
    return buf.getvalue()


class _Ev:
    chat_id = 1
    reply_to_msg_id = None

    def __init__(self):
        self.deleted = False

    async def get_reply_message(self):
        return None

    async def edit(self, *args, **kwargs):
        return None

    async def delete(self):
        self.deleted = True


def test_split_count_reads_a_number_from_1_to_10():
    assert images.split_count('5 sunset') == (5, 'sunset')
    assert images.split_count('10 wikipedia Eiffel Tower') == (10, 'wikipedia Eiffel Tower')
    assert images.split_count('5') == (5, '')
    assert images.split_count('sunset') == (None, 'sunset')
    assert images.split_count('11 cats') == (None, '11 cats')    # above the album limit: a plain query
    assert images.split_count('2024 cars') == (None, '2024 cars')  # four digits: a plain query


def _fake_sources(monkeypatch):
    """Two sources with candidates of different scores. Each URL serves its own PNG colour."""
    def commons(query):
        return [(0.9, 'Sunset A', 'Credit A', ['https://c/a.png']),
                (0.6, 'Sunset C', 'Credit C', ['https://c/c.png'])]

    def openverse(query):
        return [(0.8, 'Sunset B', 'Credit B', ['https://o/b.png']),
                (0.8, 'Sunset B again', 'Credit B2', ['https://o/b.png'])]   # same picture: listed once
    monkeypatch.setattr(webimages, 'web_candidates', lambda q: [])
    monkeypatch.setitem(images.CANDIDATES, 'Wikimedia Commons', commons)
    monkeypatch.setitem(images.CANDIDATES, 'Openverse', openverse)
    monkeypatch.setitem(images.CANDIDATES, 'Pixabay', lambda q: [])
    monkeypatch.setitem(images.CANDIDATES, 'Wikipedia', lambda q: [])
    colours = {'https://c/a.png': 'red', 'https://c/c.png': 'green', 'https://o/b.png': 'blue'}
    monkeypatch.setattr(net, 'fetch_image', lambda url, **kw: _png(colours[url]))


def test_img_n_without_a_query_shows_usage(fake_client, monkeypatch, no_delays):
    monkeypatch.setattr(ui, 'arg_of', lambda e: '5')
    asyncio.run(images.img_cmd(_Ev()))
    assert fake_client.files == []
