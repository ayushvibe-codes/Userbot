"""The VS card: chart data, what the card says, the .search vs query, and real renders."""
import asyncio

import pytest
from PIL import Image

from bot.charts import vscard
from bot.web import search

DATA = {'aspects': ['Camera', 'Battery', 'Price', 'Display'], 'scores': [[9, 7], [8, 9], [6.5, 8], [9, 9]]}


def test_chart_line_is_read_and_clamped():
    line = 'Both are good.\nCHART: {"aspects":["Camera","Price"],"scores":[[9,12],[6,8]]}'
    answer, data = vscard.parse_chart(line, 2)
    assert answer == 'Both are good.' and data['scores'] == [[9, 10], [6, 8]]


def test_two_sided_card_shows_scores_leader_and_advantage():
    left, right = vscard.duel_facts(['Pixel', 'iPhone'], DATA['aspects'], DATA['scores'])
    assert (left['badge'], right['badge']) == ('#2', 'LEADING')
    assert ('PRICE', 6.5) in left['bars'] and left['percent'] + right['percent'] == 100
    assert left['advantage'] == 'CAMERA (+2)' and right['advantage'] == 'PRICE (+1.5)'


def test_fewer_metrics_are_never_padded_with_made_up_ones():
    sides = vscard.duel_facts(['A', 'B'], ['Speed'], [[5, 5]])
    for side in sides:
        assert side['gauges'] == [('SPEED', 5)] and side['bars'] == []
        assert side['badge'] == 'TIED' and side['advantage'] == 'NONE'


def test_bad_picture_files_are_ignored(tmp_path):
    good, bad = tmp_path / 'a.png', tmp_path / 'b.png'
    Image.new('RGBA', (2000, 1000), (200, 0, 0, 128)).save(good)
    bad.write_bytes(b'not a picture')
    assert max(vscard._picture(str(good)).size) <= 900
    assert vscard._picture(str(bad)) is None and vscard._picture(None) is None


@pytest.mark.parametrize('names', [['Pixel 9', 'iPhone 16'], ['A', 'B', 'C'], ['Python', 'Java', 'Go', 'Rust']])
def test_render_is_a_16_by_9_jpeg(tmp_path, names):
    picture = tmp_path / 'p.png'
    Image.new('RGB', (600, 400), (200, 80, 20)).save(picture)
    data = {'aspects': DATA['aspects'], 'scores': [[7 + (i % 3) for i in range(len(names))]] * 4}
    pictures = [str(picture)] + [None] * (len(names) - 1)
    path = asyncio.run(vscard.render(names, data, pictures, str(tmp_path / 'v.jpg')))
    assert Image.open(path).size == (1920, 1080)


@pytest.mark.parametrize('scores', [[[0, 0]], [[10, 10]], [[0, 10]] * 6])
def test_awkward_names_and_scores_still_draw(tmp_path, scores):
    names = ['<b>{x}</b> ' + 'very long name ' * 8, '日本語 العربية 🚀']
    data = {'aspects': ['An extremely long aspect name here'] * len(scores), 'scores': scores}
    path = vscard.draw_card(names, data, [None, None], str(tmp_path / 'v.jpg'))
    assert Image.open(path).size == (1920, 1080)


def test_search_vs_is_parsed_as_a_comparison():
    assert search.parse('vs a | b', '') == ('vs', 'a | b')
