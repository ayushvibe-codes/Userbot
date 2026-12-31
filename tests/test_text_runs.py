"""Quote and chart text: runs, emoji splitting, and emoji glyphs."""


def test_emoji_glyph_draws_colour_when_the_font_is_installed():
    from bot.charts import draw
    glyph = draw.emoji_glyph('🔥', 30)
    if draw._color_font() is None:
        assert glyph is None
    else:
        assert glyph is not None and glyph.height == 30 and glyph.mode == 'RGBA'


def test_emoji_runs_are_split_from_text():
    from bot.charts import draw
    runs = draw.text_runs('Hi 🔥👍🏽!')
    assert ''.join(piece for piece, _ in runs) == 'Hi 🔥👍🏽!'
    assert ('🔥👍🏽', draw.EMOJI) in runs


def test_chart_text_is_split_into_runs_without_boxes():
    from bot.charts import draw
    from bot.quotes import fonts
    runs = draw.text_runs('Ab中')
    assert ''.join(piece for piece, _ in runs) == 'Ab中'
    if fonts.fallback_face('中', 0):
        assert len(runs) == 2 and runs[1][1] == fonts.fallback_face('中', 0)
