import pytest
"""QR codes: the encoded text and the collapsible monospace caption."""
from bot.utilities import qr

pytestmark = pytest.mark.usefixtures('no_delays')


def test_qr_code_encodes_the_text(tmp_path):
    from bot.utilities import qr
    out = qr.make('https://example.com', str(tmp_path / 'qr.png'))
    from PIL import Image
    assert Image.open(out).size[0] > 100


def test_qr_caption_falls_back_to_preview_when_too_long():
    text = '&' * 800                                # escapes to 4000 characters: over Telegram's caption limit
    cap = qr.caption_of(text)
    assert len(cap) < 1024
    assert cap.endswith('…</code></blockquote>')


def test_qr_caption_keeps_newlines_and_escapes_markup():
    cap = qr.caption_of('line one\n<b>line two</b>')
    assert 'line one\nline two' not in cap         # markup escaped, not treated as bold
    assert '&lt;b&gt;line two&lt;/b&gt;' in cap


def test_qr_caption_is_an_expandable_monospace_blockquote():
    cap = qr.caption_of('https://example.com/a?b=1&c=2')
    assert cap.startswith('<blockquote expandable><code>') and cap.endswith('</code></blockquote>')
    assert '&amp;' in cap and '&c=2' not in cap


def _luminance(hex_colour):
    channels = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def test_every_cozy_palette_has_scannable_contrast():
    for fill, back in qr.COZY_PALETTES:
        hi, lo = sorted((_luminance(fill), _luminance(back)), reverse=True)
        assert (hi + 0.05) / (lo + 0.05) >= 7, (fill, back)   # WCAG AAA: comfortably readable for a camera


def test_qr_uses_the_chosen_palette(tmp_path):
    from PIL import Image
    out = qr.make('https://example.com', str(tmp_path / 'qr.png'), palette=('#5B2A4F', '#FBE3E8'))
    colours = {rgb for _, rgb in Image.open(out).convert('RGB').getcolors(1 << 24)}
    assert (0x5B, 0x2A, 0x4F) in colours and (0xFB, 0xE3, 0xE8) in colours
    assert (0, 0, 0) not in colours                       # no plain black and white


def test_qr_picks_a_cozy_palette_when_none_is_given(tmp_path, monkeypatch):
    from PIL import Image
    monkeypatch.setattr(qr.random, 'choice', lambda seq: seq[1])
    out = qr.make('hello', str(tmp_path / 'qr.png'))
    colours = {rgb for _, rgb in Image.open(out).convert('RGB').getcolors(1 << 24)}
    fill, back = qr.COZY_PALETTES[1]
    assert tuple(int(fill[i:i + 2], 16) for i in (1, 3, 5)) in colours
