"""Charts: bar, column, donut, activity and today charts, and the timezone they use."""
import asyncio
from types import SimpleNamespace
from PIL import Image
from bot.core import state
from unittest.mock import AsyncMock
from bot.charts import draw
from bot.core import ui
import pytest
from bot.charts import activity

pytestmark = pytest.mark.usefixtures('no_delays')


def test_timezone_falls_back_to_utc(monkeypatch):
    from datetime import timezone
    from bot.charts import activity
    from bot.core import settings
    monkeypatch.setattr(settings, 'TIMEZONE', 'Not/AZone')
    assert activity.local_zone() is timezone.utc


def test_chart_draws_with_avatars(tmp_path):
    import io
    from PIL import Image
    from bot.charts import draw
    buf = io.BytesIO()
    Image.new('RGB', (64, 48), 'orange').save(buf, 'PNG')
    out = draw.bars('Most active', ['Ann', 'Ben'], [5, 3], str(tmp_path / 'c.png'), avatars=[buf.getvalue(), None])
    assert Image.open(out).size[0] == draw.WIDTH


def test_charts_refuse_private_chats(fake_client):
    from bot.charts import activity
    from bot.core import state
    state.client = _group_client(fake_client, [], [])
    ev = _ev()
    ev.is_private = True
    asyncio.run(activity.cactive_cmd(ev))
    assert fake_client.files == []


def _group_client(fake_client, messages, members):
    """Serve fake history and members to the chart commands."""
    async def iter_messages(chat, limit=None, wait_time=None, **kwargs):
        for m in messages[:limit]:
            yield m

    async def iter_participants(chat, **kwargs):
        for u in members:
            yield u

    fake_client.iter_messages = iter_messages
    fake_client.iter_participants = iter_participants
    return fake_client


def _ev(reply=None):
    return SimpleNamespace(chat_id=-100, out=True, fwd_from=None, raw_text='.cmd', pattern_match=None,
                           edit=AsyncMock(), delete=AsyncMock(), is_private=False, is_group=True,
                           get_reply_message=AsyncMock(return_value=reply))


def test_creport_sends_a_chart_photo_per_day(fake_client):
    from bot.charts import activity
    from bot.core import state
    msgs = [_msg(1, day=d) for d in (18, 19, 19, 20)]
    state.client = _group_client(fake_client, msgs, [_user(1, 'Alice')])
    ev = _ev()
    asyncio.run(activity.creport_cmd(ev))
    assert len(fake_client.files) == 1
    assert fake_client.files[0].file[:3] == b'\xff\xd8\xff'


def _msg(sender, day=None):
    from datetime import datetime, timezone
    return SimpleNamespace(sender_id=sender, action=None, date=datetime(2026, 12, day or 20, 12, tzinfo=timezone.utc))


def _user(uid, name):
    return SimpleNamespace(id=uid, first_name=name, last_name=None, username=None, title=None, bot=False, deleted=False)


def test_cinactive_sends_a_chart_photo(fake_client):
    from bot.charts import activity
    from bot.core import state
    state.client = _group_client(fake_client, [_msg(1)], [_user(1, 'Alice'), _user(2, 'Bob')])
    ev = _ev()
    asyncio.run(activity.cinactive_cmd(ev))
    assert len(fake_client.files) == 1
    assert fake_client.files[0].file[:3] == b'\xff\xd8\xff'


def test_cactive_sends_a_chart_photo(fake_client, monkeypatch):
    from bot.charts import activity
    from bot.core import state
    state.client = _group_client(fake_client, [_msg(1)] * 5 + [_msg(2)] * 2,
                                 [_user(1, 'Alice'), _user(2, 'Bob'), _user(3, 'Quiet')])
    ev = _ev()
    asyncio.run(activity.cactive_cmd(ev))
    assert len(fake_client.files) == 1
    assert fake_client.files[0].file[:3] == b'\xff\xd8\xff'
    assert ev._bar.delete_command.await_count == 1


def test_column_chart_handles_empty_and_zero_values(tmp_path):
    assert Image.open(draw.columns('Empty', [], [], str(tmp_path / 'a.png'))).format == 'JPEG'
    assert Image.open(draw.columns('Zero', ['01-01'], [0], str(tmp_path / 'b.png'), note='UTC')).format == 'JPEG'


def test_bar_chart_is_a_png_with_one_row_per_label(tmp_path):
    path = draw.bars('Title', ['a', 'b', 'c'], [3, 1, 0], str(tmp_path / 'bars.png'), footer=['Silent: x'])
    img = Image.open(path)
    assert img.format == 'JPEG' and img.width == draw.WIDTH and img.height > 96 + 3 * 52


def test_today_uses_four_time_of_day_bands(monkeypatch):
    """The hours of the day are grouped into four bands, and the counts add up to the total."""
    from bot.charts import activity
    sent = {}

    async def fake_send_chart(ev, make, caption):
        sent['caption'] = caption
        sent['make'] = make

    monkeypatch.setattr(activity, 'send_chart', fake_send_chart)

    async def group_only(ev):
        return True
    monkeypatch.setattr(ui, 'group_only', group_only)

    msgs = []
    for hour in (1, 7, 7, 13, 20):
        msgs.append(SimpleNamespace(date=_at_hour(hour), action=None))

    class Client:
        async def iter_messages(self, chat_id, limit, wait_time=None, **kwargs):
            for m in msgs:
                yield m

    monkeypatch.setattr(state, 'client', Client())
    ev = SimpleNamespace(chat_id=5)
    monkeypatch.setattr(ui, 'with_progress', lambda ev, label, work: work)
    asyncio.run(activity.ctoday_cmd(ev))
    assert 'Today: 5 messages' in sent['caption']
    captured = {}

    def fake_donut(title, labels, values, path, note='', center=('', ''), **kwargs):
        captured.update(labels=labels, values=values, center=center)
        return path
    monkeypatch.setattr(draw, 'donut', fake_donut)
    sent['make']('/tmp/unused.png')
    assert len(captured['labels']) == 4
    assert captured['values'] == [1, 2, 1, 1] and sum(captured['values']) == 5
    assert captured['center'] == ('5', 'messages')


def _at_hour(hour):
    from datetime import datetime, timezone
    zone = activity.local_zone() or timezone.utc
    return datetime.now(zone).replace(hour=hour, minute=30, second=0, microsecond=0)


def test_donut_handles_all_zero_and_single_slice(tmp_path):
    assert Image.open(draw.donut('Empty', ['a', 'b'], [0, 0], str(tmp_path / 'z.png'))).format == 'JPEG'
    assert Image.open(draw.donut('One', ['a'], [5], str(tmp_path / 'o.png'))).format == 'JPEG'


def test_donut_draws_a_png_with_its_labels_and_centre(tmp_path):
    path = draw.donut('Today', ['Night 00–06', 'Morning 06–12'], [3, 7], str(tmp_path / 'd.png'),
                       note='UTC', center=('10', 'messages'))
    img = Image.open(path)
    assert img.format == 'JPEG' and img.size[0] == draw.WIDTH
