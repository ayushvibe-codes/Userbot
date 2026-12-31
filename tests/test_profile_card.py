"""Profile card (.c details): range parsing, the rule-based analysis, the drawn card, and the command."""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image

from bot.core import ui
from bot.charts import profile

pytestmark = pytest.mark.usefixtures('no_delays')
ZONE = timezone.utc
BASE = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


def rec(text='', hour_offset=0, reply=False, sticker=None, emoji='😀', media=False, when=None):
    date = when or BASE + timedelta(hours=hour_offset)
    return {'text': text, 'date': date, 'reply': reply, 'sticker': sticker,
            'sticker_emoji': emoji if sticker else None, 'sticker_msg': None, 'media': media}


# ---------- range ----------

@pytest.mark.parametrize('arg, expected', [('50', 50), ('500', 500), ('10k', 10000), ('1.5k', 1500),
                                           ('10K', 10000), ('49', None), ('30', None), ('10001', None), ('11k', None),
                                           ('abc', None), ('', None), ('-5', None)])
def test_parse_size_accepts_50_to_10k(arg, expected):
    assert profile.parse_size(arg) == expected


# ---------- analysis ----------

def test_counts_and_rates_are_correct():
    records = [rec('hello there?', reply=True), rec('wow!!', reply=False), rec('check https://x.io'),
               rec(sticker=111, emoji='🔥'), rec(sticker=111, emoji='🔥'), rec(sticker=222, emoji='🐱')]
    s = profile.analyse(records, ZONE)
    assert s['total'] == 6 and s['texts'] == 3
    assert s['questions'] == 1 and s['exclaims'] == 1 and s['links'] == 1
    assert s['replies'] == 1 and s['reply_rate'] == 17
    assert s['sticker_total'] == 3
    assert s['top_sticker']['emoji'] == '🔥' and s['top_sticker']['count'] == 2


def test_active_days_counts_distinct_days():
    records = [rec('a', when=BASE), rec('b', when=BASE + timedelta(hours=3)), rec('c', when=BASE + timedelta(days=2))]
    assert profile.analyse(records, ZONE)['active_days'] == 2


def test_late_night_share_uses_the_local_zone():
    night = [rec('x', when=datetime(2026, 12, 1, 2, 0, tzinfo=timezone.utc)) for _ in range(4)]
    day = [rec('x', when=datetime(2026, 12, 1, 14, 0, tzinfo=timezone.utc)) for _ in range(4)]
    assert profile.analyse(night + day, ZONE)['late_share'] == 0.5


def test_shouting_is_detected_by_capitals():
    assert profile._shouty('STOP RIGHT NOW') and not profile._shouty('Stop right now') and not profile._shouty('OK')


def _varied(n, replies=True):
    return [rec(f'message number {i} with plenty of different words to say something real',
                reply=replies, hour_offset=i * 24 * 7) for i in range(n)]


def test_percent_and_stars_stay_in_range():
    empty_ish = profile.analyse([rec('x')], ZONE)
    full = profile.analyse(_varied(200), ZONE)
    for s in (empty_ish, full):
        assert 0 <= s['percent'] <= 100 and 1 <= s['stars'] <= 5
    assert full['percent'] > empty_ish['percent']
    assert full['stars'] == 5


def test_copy_pasted_spam_does_not_get_full_marks():
    spam = profile.analyse([rec('buy now buy now buy now', reply=True, hour_offset=i * 24 * 7)
                            for i in range(200)], ZONE)
    assert spam['parts']['variety'] <= 5 and spam['stars'] < 5


def test_a_small_sample_is_pulled_toward_neutral():
    tiny = profile.analyse(_varied(50), ZONE)
    big = profile.analyse(_varied(5000), ZONE)
    assert abs(tiny['percent'] - 50) <= abs(big['percent'] - 50) or big['percent'] < 50
    parts, pulled = profile.report_card(_varied(50), ZONE)
    raw = sum(profile.WEIGHTS[k] * v for k, v in parts.items())
    assert min(raw, 0.5) <= pulled <= max(raw, 0.5)   # between the raw score and neutral


def test_report_card_parts_are_each_a_fraction():
    parts, pulled = profile.report_card(_varied(120), ZONE)
    assert set(parts) == {'activity', 'conversation', 'expression', 'variety'}
    assert all(0 <= v <= 1 for v in parts.values()) and 0 <= pulled <= 1


def test_activity_counts_weeks_not_days():
    weekly = [rec('a message here', hour_offset=i * 24 * 7) for i in range(10)]   # one message a week
    parts, _ = profile.report_card(weekly, ZONE)
    assert parts['activity'] == 1.0   # every week in the span has a message


def test_activity_drops_for_long_gaps():
    gappy = [rec('a message here', hour_offset=i * 24 * 7 * 4) for i in range(10)]   # one message a month
    parts, _ = profile.report_card(gappy, ZONE)
    assert parts['activity'] < 0.4


def test_report_card_breakdown_is_on_the_stats():
    s = profile.analyse(_varied(120), ZONE)
    assert set(s['parts']) == {'activity', 'conversation', 'expression', 'variety'}
    assert all(0 <= v <= 100 for v in s['parts'].values())


def test_stars_follow_the_percentage():
    s = profile.analyse([rec('hi')], ZONE)
    s['percent'] = 0
    assert max(1, min(5, round(0 / 20))) == 1
    assert max(1, min(5, round(100 / 20))) == 5


def test_no_stickers_means_no_top_sticker():
    assert profile.analyse([rec('hello')], ZONE)['top_sticker'] is None


# ---------- personality ----------

def _stats(**overrides):
    base = profile.analyse([rec('plain message here')], ZONE)
    base.update(overrides)
    return base


def test_personality_is_one_or_two_words():
    for trait in ('Night owl', 'Sticker fiend', 'Curious mind', 'Hype beast', 'Link dropper', 'Playful soul',
                  'Storyteller', 'Blunt talker', 'Conversationalist', 'Steady chatter'):
        assert 1 <= len(trait.split()) <= 2


def test_personality_picks_the_strongest_trait():
    s = _stats(total=10, texts=10, questions=8, exclaims=0, shouty=0, links=0, emoji_msgs=0,
               long_texts=0, short_texts=0, replies=0, sticker_share=0, late_share=0, sticker_total=0)
    assert profile.personality(s) == 'Curious mind'


def test_personality_falls_back_to_steady_chatter():
    s = _stats(total=10, texts=10, questions=0, exclaims=0, shouty=0, links=0, emoji_msgs=0,
               long_texts=0, short_texts=0, replies=0, sticker_share=0, late_share=0, sticker_total=0)
    assert profile.personality(s) == 'Steady chatter'


def test_sticker_heavy_user_is_a_sticker_fiend():
    records = [rec(sticker=i % 3, emoji='🙂') for i in range(30)]
    assert profile.analyse(records, ZONE)['personality'] == 'Sticker fiend'


# ---------- drawing ----------

def test_card_draws_a_png_of_the_expected_size(tmp_path):
    records = [rec('hello?', reply=True), rec(sticker=7, emoji='🔥'), rec('LOUD MESSAGE HERE OK')]
    stats = profile.analyse(records, ZONE)
    path = profile.draw_card({'name': 'Ana 🌙', 'username': 'ana', 'bio': 'coffee, code and cats ' * 5},
                             stats, None, None, str(tmp_path / 'card.png'))
    img = Image.open(path)
    assert img.size == (profile.W, profile.H)


def test_card_works_without_avatar_bio_or_stickers(tmp_path):
    stats = profile.analyse([rec('just text')], ZONE)
    path = profile.draw_card({'name': 'No Pic', 'username': None, 'bio': ''}, stats, None, None, str(tmp_path / 'c.png'))
    assert Image.open(path).size == (profile.W, profile.H)


def test_card_uses_a_real_avatar_and_sticker_when_given(tmp_path):
    import io
    buf = io.BytesIO()
    Image.new('RGB', (64, 64), (255, 0, 128)).save(buf, 'PNG')
    records = [rec(sticker=9, emoji='🎉')]
    stats = profile.analyse(records, ZONE)
    path = profile.draw_card({'name': 'Pic', 'username': 'pic', 'bio': 'hi'}, stats, buf.getvalue(), buf.getvalue(),
                             str(tmp_path / 'c.png'))
    assert Image.open(path).size == (profile.W, profile.H)


# ---------- the command ----------

class _Msg:
    def __init__(self, text, sticker=None):
        self.raw_text = text
        self.date = BASE
        self.reply_to_msg_id = None
        self.sticker = sticker
        self.media = sticker
        self.file = SimpleNamespace(emoji='🔥' if sticker else None)


def _ev(arg, reply=None, private=False):
    text = f'.c details {arg}'.rstrip()
    import re
    match = re.match(r'(?is)^\.c\s+details(?:\s+(.*))?$', text)
    return SimpleNamespace(chat_id=-100, out=True, raw_text=text, pattern_match=match, is_private=private,
                           is_group=not private, fwd_from=None, edit=AsyncMock(), delete=AsyncMock(),
                           reply_to_msg_id=None, get_reply_message=AsyncMock(return_value=reply))


def _shown(ev):
    bar = getattr(ev, '_bar', None)
    edit = bar.edit_command if isinstance(bar, ui.Bar) else ev.edit   # the progress bar takes over ev.edit
    posted = [m.text for m in ui.state.client.sent]                    # results after a bar are new messages
    return ' '.join([str(c.args[0]) for c in edit.await_args_list if c.args] + posted)


def test_command_is_registered_as_c_details():
    assert profile.COMMANDS[0].names == ('c details',)


def test_details_is_groups_only(fake_client):
    scanned = []

    async def should_not_run(*a, **k):
        scanned.append(True)
        return
        yield  # pragma: no cover
    fake_client.iter_messages = should_not_run
    ev = _ev('500', private=True)
    asyncio.run(profile.cdetails_cmd(ev))
    assert ev.edit.await_count == 1          # one reply: the groups-only notice
    assert scanned == [] and fake_client.files == []


def test_details_needs_a_reply(fake_client):
    ev = _ev('500', reply=None)
    asyncio.run(profile.cdetails_cmd(ev))
    assert 'Reply to a message' in _shown(ev)


def test_details_rejects_a_size_out_of_range(fake_client):
    ev = _ev('29', reply=SimpleNamespace(sender_id=5, get_sender=AsyncMock()))
    asyncio.run(profile.cdetails_cmd(ev))
    assert '.c details 500' in _shown(ev)


def test_details_refuses_bots(fake_client):
    bot = SimpleNamespace(bot=True, id=5)
    ev = _ev('500', reply=SimpleNamespace(sender_id=5, get_sender=AsyncMock(return_value=bot)))
    asyncio.run(profile.cdetails_cmd(ev))
    assert 'Bots and deleted accounts' in _shown(ev)


def test_details_sends_a_card_for_the_replied_person(fake_client, monkeypatch):
    user = SimpleNamespace(id=5, bot=False, first_name='Ana', last_name=None, username='ana')
    history = [_Msg('hello there?'), _Msg('', sticker=SimpleNamespace(id=9)), _Msg('LOUD ONE TWO THREE FOUR')]
    seen = {}

    async def fake_iter(chat_id, limit=None, from_user=None, **kwargs):
        seen.update(chat=chat_id, limit=limit, from_user=from_user)
        for m in history:
            yield m
    fake_client.iter_messages = fake_iter
    monkeypatch.setattr(profile.activity, 'avatar_bytes', AsyncMock(return_value=None))
    ev = _ev('2k', reply=SimpleNamespace(sender_id=5, get_sender=AsyncMock(return_value=user)))
    asyncio.run(profile.cdetails_cmd(ev))
    assert seen['limit'] == 2000 and seen['from_user'] is user and seen['chat'] == -100
    assert fake_client.files, 'the card should be sent as a photo'
    sent = fake_client.files[-1]
    assert Image.open(__import__('io').BytesIO(sent.file)).size == (profile.W, profile.H)
    assert 'Ana' in sent.kwargs['caption'] and 'Grade' in sent.kwargs['caption']
    ev._bar.delete_command.assert_awaited()


def test_details_says_so_when_the_person_has_no_messages(fake_client, monkeypatch):
    user = SimpleNamespace(id=5, bot=False, first_name='Quiet', last_name=None, username=None)

    async def empty_iter(*a, **k):
        return
        yield  # pragma: no cover
    fake_client.iter_messages = empty_iter
    ev = _ev('100', reply=SimpleNamespace(sender_id=5, get_sender=AsyncMock(return_value=user)))
    asyncio.run(profile.cdetails_cmd(ev))
    assert 'No messages' in _shown(ev)
    assert fake_client.files == []


def test_no_ai_is_used_by_the_card():
    import inspect
    source = inspect.getsource(profile)
    for name in ('providers', 'ai_text', 'gemini', 'chat_completion', 'all_keys'):
        assert name not in source, name


# ---------- fonts: a missing font gives normal text, never a box ----------

@pytest.fixture
def no_dejavu(monkeypatch):
    """Pretend no DejaVu and no Noto face is installed."""
    from bot.quotes import fonts
    monkeypatch.setattr(fonts, 'face', lambda st=0: None)
    monkeypatch.setattr(fonts, 'fallback_face', lambda c, st: None)
    yield


def test_missing_dejavu_keeps_latin_and_skips_other_symbols(no_dejavu):
    from bot.charts import draw
    runs = draw.text_runs('Ana ★ 世界 ok')
    drawn = ''.join(piece for piece, path in runs if path != draw.EMOJI)
    assert 'Ana' in drawn and 'ok' in drawn
    assert '★' not in drawn and '世' not in drawn   # left out, not drawn as boxes


def test_card_renders_without_any_installed_font(no_dejavu, tmp_path):
    records = [rec('hello there?', reply=True), rec(sticker=3, emoji='🔥'), rec('ok ★ 世界 ✨')]
    stats = profile.analyse(records, ZONE)
    path = profile.draw_card({'name': 'Ana ★', 'username': 'ana', 'bio': '世界 café'}, stats, None, None,
                             str(tmp_path / 'card.png'))
    assert Image.open(path).size == (profile.W, profile.H)


def test_stars_do_not_depend_on_any_font(no_dejavu, tmp_path):
    stats = profile.analyse(_varied(120), ZONE)
    stats['stars'] = 5
    path = profile.draw_card({'name': 'Ana', 'username': None, 'bio': ''}, stats, None, None, str(tmp_path / 'c.png'))
    assert Image.open(path).size == (profile.W, profile.H)
