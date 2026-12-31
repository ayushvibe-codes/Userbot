"""Image matching and sources: how photos are scored and chosen, and source names for .img."""
import io
import urllib.error
from PIL import Image
import pytest
from bot.web import download, images, net, webimages


@pytest.fixture(autouse=True)
def no_web_engines(monkeypatch):
    for name in ('Pinterest', 'Bing', 'DuckDuckGo'):
        monkeypatch.setitem(images.CANDIDATES, name, lambda q: [])


def _png():
    buf = io.BytesIO()
    Image.new('RGB', (200, 200), 'green').save(buf, 'PNG')
    return buf.getvalue()


def test_wikipedia_network_failure_returns_nothing(tmp_path, monkeypatch):
    def broken(query):
        raise OSError('offline')

    monkeypatch.setattr(net, 'wiki_results', broken)
    monkeypatch.setattr(net, 'fetch_json', lambda url, **kw: (_ for _ in ()).throw(OSError('offline')))
    assert images.wikipedia_image('sunset', str(tmp_path / 'img.jpg')) is None


def test_wikipedia_missing_exact_title_still_uses_search_hits(tmp_path, monkeypatch):
    monkeypatch.setattr(net, 'fetch_image', lambda url, **kw: _png())
    monkeypatch.setattr(net, 'wiki_results', lambda q: [('Sunset (painting)', '', '')])

    def fetch_json(url, **kw):
        if 'page/summary/sunset' in url.lower() and 'painting' not in url.lower():
            raise urllib.error.HTTPError(url, 404, 'Not Found', None, None)   # no article titled exactly so
        return {'title': 'Sunset (painting)', 'thumbnail': {'source': 'https://x/painting.png'}}

    monkeypatch.setattr(net, 'fetch_json', fetch_json)
    found = images.wikipedia_image('sunset', str(tmp_path / 'img.jpg'))
    assert found is not None and found[0] == 'Sunset (painting)'


def test_plural_matches_singular():
    assert download.match_score('sunsets', 'Sunset over the sea') is not None


def test_no_text_is_kept_at_low_score():
    assert download.match_score('sunset') == 0.15


def test_unrelated_text_is_a_wrong_match():
    assert download.match_score('Eiffel Tower', 'Golden Gate bridge') < 0.45


def test_partial_overlap_scores_between():
    score = download.match_score('Eiffel Tower', 'Tower bridge in London')
    assert score is not None and 0.3 < score < 1.0


def test_exact_title_scores_highest():
    assert download.match_score('Eiffel Tower', 'Eiffel Tower') == 1.0


def test_source_name_alone_is_not_a_source():
    assert images.split_source('wikipedia') == (None, 'wikipedia')


def test_split_source_without_name_keeps_query():
    assert images.split_source('Eiffel Tower') == (None, 'Eiffel Tower')


def test_split_source_names_a_source():
    source, rest = images.split_source('(wikipedia) Eiffel Tower')
    assert source[0] == 'Wikipedia' and rest == 'Eiffel Tower'


def test_off_topic_pictures_rank_last_and_spellings_match():
    from bot.web import webimages
    junk = [('Picnicking Is the New Brunch', 'https://www.pinterest.com/pin/picnicking-200/'),
            ('Teens stock image. Image of adolescent', 'https://www.dreamstime.com/teens-image2133469'),
            ('How to Check Certified Mail', 'https://instantparcels.com/check-certified-mail')]
    raw = [{'title': t, 'url': f'https://x.example/{n}.jpg', 'page': p} for n, (t, p) in enumerate(junk)]
    raw.append({'title': 'Crayon Shin Chan poster', 'url': 'https://x.example/s.jpg', 'page': ''})
    found = webimages._to_candidates('Bing', raw, 'shinchan')
    assert found[0][1] == 'Crayon Shin Chan poster' and len(found) == 4
    assert found[0][0] >= 0.7
    assert webimages.on_topic('shin chan', 'Shinchan wallpaper') and not webimages.on_topic('red car', 'Red dress')
