"""Quote fonts: DejaVu only. No downloads, a simple fallback for characters a face cannot draw."""
import inspect
import os
from pathlib import Path

import pytest

from bot.quotes import fonts, layout
from bot.core import settings

HAS_DEJAVU = fonts.face(0) is not None
needs_dejavu = pytest.mark.skipif(not HAS_DEJAVU, reason='DejaVu fonts are not installed here')


def test_face_names_cover_every_style():
    assert fonts.face_name(0) == 'DejaVuSans.ttf'
    assert fonts.face_name(settings.B) == 'DejaVuSans-Bold.ttf'
    assert fonts.face_name(settings.I) == 'DejaVuSans-Oblique.ttf'
    assert fonts.face_name(settings.B | settings.I) == 'DejaVuSans-BoldOblique.ttf'
    assert fonts.face_name(settings.MONO) == 'DejaVuSansMono.ttf'


@needs_dejavu
def test_bold_face_is_a_real_file_and_not_a_copy():
    regular, bold = fonts.face(0), fonts.face(settings.B)
    assert os.path.exists(regular) and os.path.exists(bold)
    assert regular != bold
    assert not fonts.fake_bold(settings.B, bold)


@needs_dejavu
def test_plain_letters_are_drawn_as_themselves():
    assert fonts.pick('a', 0)[0] == 'a'


@needs_dejavu
def test_fullwidth_letters_map_to_plain_letters():
    char, _, path = fonts.pick('Ａ', 0)
    assert char == 'A' and path == fonts.face(0)


@needs_dejavu
def test_negative_squared_letters_become_bold_letters():
    char, style, _ = fonts.pick('\U0001F170', 0)   # 🅰
    assert char == 'A' and style & settings.B


@needs_dejavu
def test_undrawable_character_becomes_a_box():
    char, _, _ = fonts.pick('\U000E0001', 0)   # language tag: no DejaVu face draws it
    assert char == ''


@needs_dejavu
def test_renderer_measures_text_with_the_face():
    assert fonts.font(fonts.face(0)).getlength('Quote') > 0


def test_no_font_download_code_is_left():
    source = inspect.getsource(fonts)
    for word in ('urlopen', 'fetch_font', 'fetch_url', 'jsdelivr', 'fontsource', '.woff2', 'ThreadPoolExecutor'):
        assert word not in source, word


def test_renderer_no_longer_takes_a_font_family():
    assert 'fam' not in inspect.signature(layout.wrap).parameters
    assert 'fam' not in inspect.signature(layout.to_runs).parameters


def test_fonts_command_and_font_defaults_are_gone():
    from bot.commands import registry
    names = {name for cmd in registry.ALL for name in cmd.names}
    assert 'fonts' not in ' '.join(names)
    assert not hasattr(settings, 'DEFAULT_FONT') and not hasattr(settings, 'MATH') and not hasattr(settings, 'FD')


def test_config_font_key_is_removed_on_migration(isolated_config):
    import json
    with open(isolated_config.CFG, 'w') as f:
        json.dump({'font': 'pacifico', 'theme': 'dark'}, f)
    cfg = isolated_config.load_cfg()
    assert 'font' not in cfg and cfg['theme'] == 'dark'


def test_no_print_statements_left_in_the_bot():
    root = Path(__file__).resolve().parents[1]
    offenders = [p.name for p in list((root / 'bot').glob('*.py')) + [root / 'q.py'] if 'print(' in p.read_text()]
    assert not offenders, offenders


NOTO = bool(fonts.noto_regular_files())
needs_noto = pytest.mark.skipif(not fonts.fallback_face('न', 0), reason='no installed font draws Devanagari')


@needs_noto
def test_devanagari_falls_back_to_noto():
    char, _, path = fonts.pick('न', 0)
    assert char == 'न' and 'Noto' in os.path.basename(path)
    assert fonts.has(path, 'न')


@needs_noto
def test_thai_falls_back_to_noto():
    _, _, path = fonts.pick('ส', 0)
    assert 'Noto' in os.path.basename(path)


@needs_noto
def test_dejavu_still_wins_when_it_can_draw_the_character():
    _, _, path = fonts.pick('Ж', 0)
    assert os.path.basename(path).startswith('DejaVu')


@needs_noto
def test_warm_reads_every_fallback_face():
    assert fonts.warm() == len(fonts.noto_regular_files()) >= 1


def test_cjk_uses_a_cjk_font_when_installed_else_a_box(caplog):
    import logging
    fonts.BOXED.discard('中')
    with caplog.at_level(logging.INFO, logger='bot.quotes.fonts'):
        char, _, path = fonts.pick('中', 0)
        fonts.pick('中', 0)
    cjk = fonts.fallback_face('中', 0)
    if cjk:
        assert char == '中' and path == cjk
    else:
        assert char == ''
        assert sum('中' in r.getMessage() for r in caplog.records) == 1


def test_missing_noto_is_harmless(monkeypatch):
    monkeypatch.setattr(fonts, 'NOTO_FOLDERS', ('/nonexistent',))
    fonts.noto_regular_files.cache_clear()
    try:
        assert fonts.fallback_face('न', 0) is None
        assert fonts.warm() == 0
    finally:
        fonts.noto_regular_files.cache_clear()
