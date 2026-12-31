from bot.charts import draw
from bot.media import mmf
from bot.quotes import textlayout


def shown(text, **kw):
    return [''.join(run[1] for run in line) for line in textlayout.wrap(textlayout.tokens(text), 900, **kw)]


def test_arabic_words_go_right_to_left():
    assert shown('مرحبا بالعالم') == ['بالعالم مرحبا']


def test_english_is_unchanged():
    assert shown('hello (my) world') == ['hello (my) world']


def test_arabic_inside_english():
    assert shown('say مرحبا بالعالم now') == ['say بالعالم مرحبا now']


def test_english_inside_arabic_keeps_its_order():
    assert shown('مرحبا good morning صديقي') == ['صديقي good morning مرحبا']


def test_number_inside_arabic():
    assert shown('عندي 5 كتب') == ['كتب 5 عندي']


def test_each_paragraph_has_its_own_direction():
    assert shown('hi there\nمرحبا بالعالم') == ['hi there', 'بالعالم مرحبا']


def test_brackets_and_punctuation_in_arabic():
    assert shown('كتب (جديدة)!') == ['!(جديدة) كتب']


def test_chart_text_uses_the_same_order():
    pieces = [p for p, _ in draw.text_runs('مرحبا good صديقي')]
    assert ''.join(pieces) == 'صديقي good مرحبا'


def test_meme_text_uses_the_same_order():
    words = [value for _, value, _ in mmf._runs('مرحبا بالعالم') if value.strip()]
    assert words == ['بالعالم', 'مرحبا']
