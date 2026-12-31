"""Links in AI and search answers: tappable in plain text and in monospace, and never cut in half."""
from telethon.extensions import html as tl_html
from telethon import types

from bot.core import links


def _urls(markup):
    _, entities = tl_html.parse(markup)
    return [e.url for e in entities if isinstance(e, types.MessageEntityTextUrl)]


def test_bare_url_in_plain_text_becomes_a_link():
    assert _urls(links.render('See https://example.com/docs for more.')) == ['https://example.com/docs']


def test_trailing_sentence_punctuation_is_not_part_of_the_link():
    assert _urls(links.render('Read https://example.com/a.')) == ['https://example.com/a']
    assert _urls(links.render('(see https://example.com/wiki/Foo_(bar))')) == ['https://example.com/wiki/Foo_(bar)']


def test_query_string_ampersand_survives_the_link():
    assert _urls(links.render('Go https://x.com/a?b=1&c=2, bye')) == ['https://x.com/a?b=1&c=2']


def test_markdown_link_gets_its_label():
    markup = links.render('Source: [the docs](https://docs.example.org/guide)')
    assert _urls(markup) == ['https://docs.example.org/guide']
    assert '>the docs</a>' in markup


def test_url_inside_inline_code_is_still_a_link_and_the_rest_stays_monospace():
    markup = links.render('Use `https://api.example.com/v1` now')
    assert _urls(markup) == ['https://api.example.com/v1']
    assert '<code>' not in markup.split('<a ')[1]   # the URL itself is not inside the monospace span


def test_url_inside_fenced_block_is_a_link():
    markup = links.render('```\nhttps://example.com/x\n```')
    assert _urls(markup) == ['https://example.com/x']


def test_plain_text_and_html_characters_are_escaped():
    markup = links.render('5 < 6 & "quotes" https://a.io/?x=1&y=2')
    assert '&lt;' in markup and '&amp;' in markup
    assert _urls(markup) == ['https://a.io/?x=1&y=2']


def test_safe_cut_never_breaks_a_url():
    text = 'aaaa https://example.com/very/long/path/here end'
    cut = links.safe_cut(text, 20)
    assert 'https://' not in cut.split('…')[0][-8:] or cut.endswith('…')
    assert cut == 'aaaa…'


def test_safe_cut_returns_short_text_unchanged():
    assert links.safe_cut('short https://a.io', 700) == 'short https://a.io'


def test_split_text_keeps_every_url_whole():
    url = 'https://example.com/' + 'p' * 40
    text = ('word ' * 200) + url + (' word' * 200)
    pieces = links.split_text(text, 1500)
    assert all(len(p) <= 1500 for p in pieces)
    assert any(url in p for p in pieces)
    assert not any(url[:30] in p and url not in p for p in pieces)


def test_split_text_small_input_is_one_piece():
    assert links.split_text('hello there', 1500) == ['hello there']


def _plain(markup):
    """The visible text of an HTML fragment (tags removed, entities decoded)."""
    import re
    import html as h
    return h.unescape(re.sub(r'<[^>]+>', '', markup))


def test_by_default_the_link_is_hidden_behind_its_domain():
    markup = links.render('Read the docs at https://docs.python.org/3/library/asyncio.html today')
    assert _urls(markup) == ['https://docs.python.org/3/library/asyncio.html']
    assert 'https://' not in _plain(markup) and 'Python' in _plain(markup)


def test_www_links_are_links_and_never_shown_raw():
    markup = links.render('Try www.example.com/page for more')
    assert _urls(markup) == ['https://www.example.com/page']
    assert 'www.' not in _plain(markup).replace('example.com', '')   # shown as example.com, not www.


def test_a_link_is_never_shown_as_its_address():
    markup = links.render('Here: https://docs.python.org/3/')
    assert 'https://' not in _plain(markup) and 'Python' in _plain(markup)


def test_visible_text_shows_domains_never_addresses():
    text = links.visible_text('Cats at https://www.pinterest.com/search/pins/?q=cats, and www.example.org/a.')
    assert text == 'Cats at Pinterest, and Example.'
    assert 'https://' not in text and 'www.' not in text


def test_markdown_link_keeps_its_own_label():
    assert _plain(links.render('[the guide](https://g.io/x)')) == 'the guide'
