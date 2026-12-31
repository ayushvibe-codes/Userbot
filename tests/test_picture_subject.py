"""Pictures must show what the question is about."""
import pytest

from bot.ai import assistant
from bot.web import images


@pytest.mark.parametrize('question, subject', [
    ("Who's Narendra Modi?", 'Narendra Modi'),
    ('who is the WHO', 'WHO'),
    ('what is a black hole', 'black hole'),
    ('why is the sky blue', ''),
    ('how do I fix my wifi', ''),
])
def test_guess_subject(question, subject):
    assert images.guess_subject(question) == subject


def test_image_line_is_found_before_other_lines():
    assert assistant.split_image('A.\nIMAGE: Narendra Modi\nVERDICT: False') == ('A.\nVERDICT: False', 'Narendra Modi')
    assert assistant.split_image('A.\nIMAGE: NONE') == ('A.', None)


def test_weak_matches_give_no_picture(monkeypatch, tmp_path):
    monkeypatch.setattr(images, '_wiki_summary', lambda title, query: None)
    monkeypatch.setattr(images, 'gather_candidates', lambda q: [(0.4, 'WHO logo', 'x', ['https://x.example/a.png'], '')])
    assert images.find_image('Narendra Modi', str(tmp_path / 'a.jpg')) == (None, '')
