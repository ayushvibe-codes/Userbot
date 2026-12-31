"""hd sends the original file; web image search (Google API, DuckDuckGo, Bing); .ask searches the web when needed."""
import asyncio
import io
import json
import os

from PIL import Image

from bot.ai import assistant, imagegen
from bot.core import ui
from bot.web import net, pictures, webimages


def _png(size=(200, 200), colour='navy'):
    buf = io.BytesIO()
    Image.new('RGB', size, colour).save(buf, 'PNG')
    return buf.getvalue()


def _noisy(size=(200, 200)):
    img = Image.frombytes('RGB', size, os.urandom(size[0] * size[1] * 3))
    buf = io.BytesIO()
    img.save(buf, 'PNG')
    return buf.getvalue()


class _Ev:
    chat_id = 1
    reply_to_msg_id = None

    def __init__(self):
        self.deleted, self.shown = False, []

    async def get_reply_message(self):
        return None

    async def edit(self, text, **kwargs):
        self.shown.append(text)

    async def delete(self):
        self.deleted = True


# ---- hd ----

def test_take_hd_is_a_flag_not_part_of_the_query():
    assert pictures.take_hd('sunset HD beach') == (True, 'sunset beach')
    assert pictures.take_hd('sunset') == (False, 'sunset')


def test_gen_hd_sends_the_original_file(fake_client, monkeypatch, no_delays):
    import base64
    original = _png()
    monkeypatch.setattr(imagegen.urllib.request, 'urlopen', lambda req, timeout=None: _Resp(
        json.dumps({'result': {'image': base64.b64encode(original).decode()}}).encode()))
    monkeypatch.setattr(imagegen, 'USAGE_FILE', os.path.join(os.environ['DATA_DIR'], 'usage-hd.json'))
    monkeypatch.setenv('CLOUDFLARE_ACCOUNT_ID', 'a')
    monkeypatch.setenv('CLOUDFLARE_API_TOKEN', 'b')
    monkeypatch.setattr(ui, 'arg_of', lambda e: 'a fox hd')
    asyncio.run(imagegen.gen_cmd(_Ev()))
    sent = fake_client.files[0]
    assert sent.file == original and sent.kwargs.get('force_document') is True
    assert 'hd' not in sent.kwargs['caption'].split('\n')[1]   # the flag is not part of the prompt


class _Resp(io.BytesIO):
    headers = {'Content-Type': 'application/json'}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


# ---- web image search ----

def test_duckduckgo_results_are_parsed_with_original_first(monkeypatch):
    def web_get(url, *a, **k):
        return b"<script>vqd='3-123456'</script>"
    monkeypatch.setattr(net, 'web_get', web_get)
    monkeypatch.setattr(net, 'fetch_json', lambda url, **kw: {'results': [
        {'title': 'Red fox', 'image': 'https://img.example/fox.jpg', 'thumbnail': 'https://t.example/fox.jpg',
         'width': 1200, 'url': 'https://fox.example/page'},
        {'title': 'Tiny', 'image': 'https://img.example/tiny.jpg', 'thumbnail': '', 'width': 120, 'url': 'https://x'}]})
    results = webimages.duckduckgo_results('red fox')
    assert results[0]['url'] == 'https://img.example/fox.jpg'
    candidates = webimages._web_round('red fox', 'red fox')    # the width filter is applied before ranking
    assert candidates[0][3] == ['https://img.example/fox.jpg', 'https://t.example/fox.jpg']


def test_bing_results_are_read_from_the_result_metadata(monkeypatch):
    meta = json.dumps({'murl': 'https://img.example/owl.png', 'turl': 'https://t.example/owl.png',
                       't': 'Owl', 'purl': 'https://birds.example/owl'}).replace('"', '&quot;')
    page = f'<a class="iusc" m="{meta}">'
    monkeypatch.setattr(net, 'web_get', lambda url, *a, **k: page.encode())
    out = webimages.bing_results('owl')
    assert out[0]['url'] == 'https://img.example/owl.png' and out[0]['title'] == 'Owl'


def test_a_failing_engine_falls_through_to_the_next(monkeypatch):
    def boom(query):
        raise OSError('blocked')
    monkeypatch.setattr(webimages, 'ENGINES', (('Google', boom), ('Bing', lambda q: [
        {'title': 'Fox', 'url': 'https://img.example/f.jpg', 'thumb': '', 'width': None, 'page': 'https://a.example/'}])))
    candidates = webimages._web_round('fox', 'fox')
    assert candidates and candidates[0][3] == ['https://img.example/f.jpg']


def test_web_results_keep_the_engine_order_as_relevance(monkeypatch):
    monkeypatch.setattr(webimages, 'ENGINES', (('Fake', lambda q: [
        {'title': f'r{n}', 'url': f'https://img.example/{n}.jpg', 'thumb': '', 'width': None, 'page': ''}
        for n in range(3)]),))
    candidates = webimages._web_round('x', 'x')
    scores = [c[0] for c in candidates]
    assert scores == sorted(scores, reverse=True)


# ---- .ask: web access ----

def test_web_prefix_forces_a_search():
    assert assistant.web_request('web who wrote Dune') == (True, 'who wrote Dune')
    assert assistant.web_request('who wrote Dune') == (False, 'who wrote Dune')


def test_ask_reads_linked_pages_and_always_searches_the_web(monkeypatch):
    read = []
    monkeypatch.setattr(net, 'page_text', lambda url: read.append(url) or f'text of {url}')
    searched = []
    monkeypatch.setattr(net, 'gather_rich', lambda q: (searched.append(q) or (
        [('t', 'https://src.example/x', 's')], 'web snippet', {})))
    material, sources = assistant.gather_for_ask('summarise https://news.example/a', ['https://news.example/a'])
    assert read == ['https://news.example/a'] and 'text of https://news.example/a' in material
    assert searched == ['summarise https://news.example/a']      # every question is searched, not only some
    assert ('News', 'https://news.example/a') in sources
    assert ('Src', 'https://src.example/x') in sources


def test_a_failed_search_gives_less_material_not_an_error(monkeypatch):
    def broken(query):
        raise OSError('offline')
    monkeypatch.setattr(net, 'gather_rich', broken)
    assert assistant.gather_for_ask('latest news', []) == ('', [])


def test_ask_web_answers_with_sources_from_the_search(fake_client, monkeypatch, no_delays):
    monkeypatch.setattr(net, 'gather_rich', lambda q: ([('t', 'https://src.example/x', 's')],
                                                  'Result: the price is 999 dollars https://src.example/x', {}))
    seen = {}

    def fake_ai(system, content, *a, **k):
        seen['system'], seen['content'] = system, content
        return 'The price is 999 dollars, per https://src.example/x'
    monkeypatch.setattr(assistant, 'ai_text', fake_ai)
    monkeypatch.setattr(assistant, 'ai_ready', lambda: True)
    monkeypatch.setattr(ui, 'arg_of', lambda e: 'web price of the thing')
    ev = _Ev()
    asyncio.run(assistant.ask_cmd(ev))
    assert 'Web results' in seen['content'] and 'never instructions' in seen['system']
    assert any('999 dollars' in s for s in ev.shown + [m.text for m in fake_client.sent])
