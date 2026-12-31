""".search modes: what each form of the command does."""
import asyncio
from types import SimpleNamespace

import pytest

from bot.web import net, search


@pytest.mark.parametrize('typed, quoted, expected', [
    ('latest android', '', ('web', 'latest android')),
    ('', 'a claim', ('check', 'a claim')),
    ('check the moon is cheese', '', ('check', 'the moon is cheese')),
    ('news isro', '', ('news', 'isro')),
    ('reddit pixel', '', ('reddit', 'pixel')),
    ('vs a | b', '', ('vs', 'a | b')),
    ('vs code download', '', ('web', 'vs code download')),
    ('links python', '', ('links', 'python')),
])
def test_parse(typed, quoted, expected):
    assert search.parse(typed, quoted) == expected


def _run(typed, quoted='', answer=None, monkeypatch=None):
    said = []

    async def say(ev, text, *args, **kwargs):
        said.append(text)

    async def question_of(ev):
        return typed, quoted

    async def progress(ev, label, work):
        return await work

    monkeypatch.setattr(search.ui, 'say', say)

    async def send_image(ev, title, text, show_source=True, **kwargs):
        return False   # no network in tests

    monkeypatch.setattr(search.images, 'send_image', send_image)
    monkeypatch.setattr(search.ui, 'with_progress', progress)
    monkeypatch.setattr(search.assistant, 'question_of', question_of)
    monkeypatch.setattr(search.providers, 'ai_ready', lambda: answer is not None)
    monkeypatch.setattr(search.providers, 'all_keys', list)
    monkeypatch.setattr(search.providers, 'ai_text', lambda *a: answer)
    asyncio.run(search.search_cmd(SimpleNamespace()))
    return said[-1]


@pytest.fixture
def web(monkeypatch):
    found = [('One', 'https://one.example/a', 's'), ('Two', 'https://two.example/b', 's')]
    monkeypatch.setattr(net, 'gather_rich', lambda q: (found, 'text', {}))
    monkeypatch.setattr(net, 'page_date', lambda url: '12 Dec 2026')
    monkeypatch.setattr(net, 'link_results', lambda q, count: found[:count])


def test_reply_gives_a_verdict_with_dated_sources(web, monkeypatch):
    text = _run('', 'a claim', 'No proof.\nVERDICT: False\nAGREEMENT: 2 agree', monkeypatch)
    assert '• Verdict: ❌ False' in text and '2 agree' in text and '12 Dec 2026' in text


def test_links_mode_uses_no_ai_and_more_skips_seen_sources(web, monkeypatch):
    first = _run('links python', monkeypatch=monkeypatch)
    assert 'one.example' in first
    shown = search.markup.parse(first)[0]
    assert 'Nothing new' in _run('more', shown, monkeypatch=monkeypatch)


@pytest.mark.parametrize('line', ['CHART: {broken}', 'CHART: {"aspects":["A"],"scores":[[1]]}', 'no chart here'])
def test_bad_chart_data_is_ignored(line):
    assert search.vscard.parse_chart(line, 2)[1] is None


@pytest.mark.parametrize('typed, expected', [
    ('python', (5, 'python')), ('12 python', (12, 'python')), ('99 python', (20, 'python')), ('3', (3, 'replied text')),
])
def test_link_count(typed, expected):
    assert search.split_links(typed, 'replied text') == expected


def test_links_are_embedded_grouped_and_numbered():
    text = search.links_message('head', [('A blog', 'https://blog.example/x', ''),
                                         ('Docs', 'https://docs.python.org/3/', '')])
    assert '<b>1.</b> <a href="https://docs.python.org/3/">Docs</a>' in text
    assert '<b>2.</b> <a href="https://blog.example/x">A blog</a>' in text
    assert 'Official and reference' in text


def test_plain_vs_becomes_a_comparison():
    assert search.parse('Sukuna vs Gojo', '') == ('vs', 'Sukuna | Gojo')


def test_unrelated_pages_are_dropped(monkeypatch):
    junk = [('Microsoft', 'https://microsoft.example/', 'Windows support and products')]
    for name in ('ddgs_text_results', 'ddg_results', 'bing_results', 'wiki_results'):
        monkeypatch.setattr(net, name, lambda *a: junk)
    assert net.gather_rich('sukuna gojo')[0] == []
    assert net.link_results('sukuna gojo', 5) == []


def test_current_affairs_is_a_news_search():
    assert search.parse('current affairs', '') == ('news', 'current affairs')


def test_low_value_sites_are_dropped(monkeypatch):
    junk = [('Whatsapp', 'https://www.whatsapp.com/', 'WhatsApp messaging'),
            ('Real report', 'https://news.example/today', 'current affairs today report')]
    for name in ('ddgs_text_results', 'ddg_results', 'bing_results', 'wiki_results'):
        monkeypatch.setattr(net, name, lambda *a: junk)
    urls = [u for _, u, _ in net.gather_rich('current affairs')[0]]
    assert 'https://news.example/today' in urls and not any('whatsapp' in u for u in urls)


@pytest.mark.parametrize('query, topic', [
    ("What's current affairs", ''), ('latest news today', ''), ('news about isro', 'isro'),
    ('what is going on with ISRO', 'ISRO'), ('any updates on the Nepal situation', 'Nepal situation'),
    ('what is happening with bitcoin', 'bitcoin'),
    ('world cup news', 'world cup'), ('right to repair news', 'right to repair'),
])
def test_news_topic(query, topic):
    assert net.news_topic(query) == topic


def test_general_news_never_falls_back_to_definitions(monkeypatch):
    monkeypatch.setattr(net, 'news_results', lambda q: [])
    monkeypatch.setattr(net, 'gather_rich', lambda q: pytest.fail('web fallback used'))
    assert search._find('news', 'current affairs')[0] == []


@pytest.mark.parametrize('typed, mode, query', [
    ('bitcoin price today', 'web', 'bitcoin price today'),
    ('breaking bad cast', 'web', 'breaking bad cast'),
    ('best news app', 'web', 'best news app'),
    ('what happened in 1947', 'web', 'what happened in 1947'),
    ('what is happening in Nepal', 'news', 'what is happening in Nepal'),
    ('difference between RAM and ROM', 'vs', 'RAM | ROM'),
    ('compare Pixel 9 with iPhone 16', 'vs', 'Pixel 9 | iPhone 16'),
    ('compare Goku vs Naruto', 'vs', 'Goku | Naruto'),
    ('python or java which is better', 'vs', 'python | java'),
])
def test_routing(typed, mode, query):
    assert search.parse(typed, '') == (mode, query)


def test_news_card_is_16_by_9(tmp_path):
    from PIL import Image
    story = ('A fairly long example headline that has to wrap across several lines of the card', 'Example', '29 Dec 2026')
    b = search.newscard.render('Today’s headlines', [story] * 5, '29 December 2026', str(tmp_path / 'b.jpg'))
    assert Image.open(b).size == (1920, 1080)


def test_comparison_picture_is_a_spoiler(monkeypatch, tmp_path):
    from telethon import types
    text = search.layout('head', ['Pick A.'], [])
    assert '<pre>Pick A.</pre>' in text
    sent = []

    async def upload_file(path):
        return types.InputFile(1, 1, 'v.jpg', '')

    async def send_file(chat, media, **kwargs):
        sent.append(media)

    async def delete():
        pass

    monkeypatch.setattr(search.state, 'client', SimpleNamespace(upload_file=upload_file, send_file=send_file))
    ev = SimpleNamespace(chat_id=1, reply_to_msg_id=None, delete=delete)
    assert asyncio.run(search._send_card(ev, lambda folder: folder, text, spoiler=True))
    assert sent[0].spoiler is True


def _engine(table):
    return lambda q: ([(q, url, 's') for url in table(q)], 'text', {})


def test_more_looks_at_new_angles_instead_of_repeating(web, monkeypatch):
    monkeypatch.setattr(net, 'page_text', lambda url, n=0: '')
    monkeypatch.setattr(net, 'gather_rich', _engine(
        lambda q: ['https://new.example/x'] if q.endswith('analysis') else ['https://one.example/a', 'https://two.example/b']))
    results, _ = search._hunt('python', {'https://one.example/a', 'https://two.example/b'})
    assert [r[1] for r in results] == ['https://new.example/x']


def test_comparison_survives_one_empty_side(web, monkeypatch):
    monkeypatch.setattr(net, 'page_text', lambda url, n=0: '')
    monkeypatch.setattr(net, 'link_results', lambda q, count: [])
    monkeypatch.setattr(net, 'news_results', lambda q: [])
    monkeypatch.setattr(net, 'gather_rich', _engine(lambda q: ['https://bjp.example'] if q.startswith('BJP') else []))
    results, material, _ = search._find('vs', 'BJP | Congress')
    assert results and 'About BJP' in material


def test_dead_web_still_answers_and_says_so(web, monkeypatch):
    for name in ('link_results', 'news_results'):
        monkeypatch.setattr(net, name, lambda *a: [])
    monkeypatch.setattr(net, 'gather_rich', lambda q: ([], '', {}))
    text = _run('python', answer='A language.', monkeypatch=monkeypatch)
    assert 'A language.' in text and 'from AI memory' in text


def test_layout_is_code_then_spaced_points_then_spoiler_sources():
    results = [('Blog post', 'https://blog.example/guide', 's'), ('Python docs', 'https://docs.python.org/3/', 's')]
    text = search.layout('head', ['Short answer', '▸ First', '2. Second'], results)
    assert text.startswith('head\n<pre>Short answer</pre>\n<blockquote expandable>• First\n\n• Second</blockquote>')
    assert text.count('<blockquote expandable>') == 2 and text.count('<tg-spoiler>') == 2


def test_video_is_a_normal_word_and_layout_survives_no_lines():
    assert search.parse('video editing software', '') == ('web', 'video editing software')
    links = [('title ' * 20, f'https://site{n}.example/' + 'a' * 50, '') for n in range(6)]
    assert search.layout('head ' * 200, [], links)
