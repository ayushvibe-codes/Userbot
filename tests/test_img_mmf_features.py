"""Line spacing in .mmf, search operators in .img, and .help img."""
from bot.commands import guide
from bot.media import mmf
from bot.web import images


def test_mmf_keeps_line_breaks_and_spacing():
    top, bottom = mmf.parse_args('me after\n\nexams   are over')[1:3]
    assert top == '' and mmf._wrap_text(bottom, 20, 2000) == ['ME AFTER', '', 'EXAMS   ARE OVER']


def test_operators_reach_the_search_untouched():
    for query in ('avatar -movie', '"this is fine" meme', 'dark site:pinterest.com', 'ps5 OR xbox'):
        assert images.parse_img_args(query)[4] == query and images.OPERATORS.search(query)
    assert images.parse_img_args('logo filetype:png')[0] is True
    assert images.GIF_WORD.search('cat -gif') and not images.GIF_WORD.search('gift box')


def test_img_help_names_no_outside_service():
    text = guide.img_help().lower()
    assert 'filetype:png' in text and 'gmage' not in text and '@' not in text
    assert len(images.markup.parse(guide.img_help())[1]) <= 100


def test_operator_search_is_asked_inline_as_typed(monkeypatch):
    import asyncio
    asked = []

    async def inline_query(bot, query):
        asked.append((bot, query))
        return []

    monkeypatch.setattr(images.state, 'client', type('C', (), {'inline_query': staticmethod(inline_query)})())
    images._ASKED.clear()
    asyncio.run(images._ask_bot('gmagebot', 'avatar -movie', 1))
    assert asked == [('gmagebot', 'avatar -movie')]


def test_comparison_names_are_split():
    from bot.web import search
    mode, query = search.parse('Who’s better Modi vs Rahul Gandhi', '')
    assert mode == 'vs' and search._sides(query) == ['Modi', 'Rahul Gandhi']


def test_count_and_hd_are_given_in_brackets():
    assert images.parse_img_args('Gojo 1')[:2] == (False, None) and images.parse_img_args('Gojo 1')[4] == 'Gojo 1'
    assert images.parse_img_args('Gojo (1)')[:2] == (False, 1)
    assert images.parse_img_args('Gojo (1 hd)')[:2] == (True, 1)


def test_an_added_source_becomes_a_site_search(monkeypatch):
    monkeypatch.setattr(images, 'saved_sources', lambda: {'red': 'reddit.com'})
    assert images.parse_img_args('cats (red)')[4] == 'cats site:reddit.com'
