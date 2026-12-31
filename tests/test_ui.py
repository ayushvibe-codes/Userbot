"""Reply cards, progress bars, and how commands reply when their message is gone."""
from bot.core import ui
import asyncio
from types import SimpleNamespace
from bot.core import state


def test_detail_lines_are_in_one_blockquote():
    out = ui.card('Done', ['one', 'two'], note='bye')
    assert '<blockquote>one\ntwo</blockquote>' in out and out.endswith('bye')


def test_emoji_title_is_kept_as_is():
    assert ui.card('⭐ Ready').startswith('<b>⭐ Ready</b>')


def test_unknown_title_gets_default_icon_and_small_caps():
    out = ui.card('Some new thing')
    assert out.startswith(f'<b>{ui.DEFAULT_ICON} ')
    assert ui.small('Some new thing') in out


def test_known_title_gets_its_icon():
    assert ui.card('Usage', ['x']).startswith('<b>💡 ')


def test_progress_bar_shows_percent_only_and_fills():
    from bot.core import ui
    assert ui.progress_bar(0) == '▱' * 10
    assert ui.progress_bar(50) == '▰' * 5 + '▱' * 5
    assert ui.progress_bar(100) == '▰' * 10


def test_say_posts_a_new_message_when_the_command_message_is_gone(monkeypatch):
    from bot.core import ui
    sent = []

    class Gone:
        chat_id = 42

        async def edit(self, *a, **k):
            raise RuntimeError('MessageIdInvalidError')

    class Client:
        async def send_message(self, chat, text=None, **kw):
            sent.append((chat, text))
            return SimpleNamespace(id=9)

    monkeypatch.setattr(state, 'client', Client())
    asyncio.run(ui.say(Gone(), 'Summary done'))
    assert sent and sent[0][0] == 42 and 'Summary done' in sent[0][1]
