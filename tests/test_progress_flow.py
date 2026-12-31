"""The life of a progress bar: shown at once, redrawn on a timer, deleted before the result, never left behind."""
import asyncio
from types import SimpleNamespace

from bot.core import ui


class Chat:
    """A command message and the chat around it. Every visible change is recorded in order."""

    def __init__(self, fake_client, edit_delay=0.0):
        self.log, self.delay, self.messages = [], edit_delay, {}
        fake_client.send_message = self.send_message
        self.ev = SimpleNamespace(chat_id=5, reply_to_msg_id=None, edit=self.editor(0), delete=self.deleter(0))
        self.messages[0] = '.cmd'

    def editor(self, key):
        async def edit(text, **_):
            await asyncio.sleep(self.delay)
            assert key in self.messages, 'edited a deleted message'
            self.messages[key] = text
            self.log.append(('edit', key, text))
        return edit

    def deleter(self, key):
        async def delete():
            self.messages.pop(key, None)
            self.log.append(('delete', key, ''))
        return delete

    async def send_message(self, chat, text=None, **_):
        key = len(self.log) + 1
        self.messages[key] = text
        self.log.append(('send', key, text))
        return SimpleNamespace(edit=self.editor(key), delete=self.deleter(key))

    def percents(self):
        return [int(text.split('%')[0].split()[-1]) for _, _, text in self.log if '%' in (text or '')]

    def bars_left(self):
        return [t for t in self.messages.values() if '▱' in t or '▰' in t]


async def work(seconds=0.0, value='ok'):
    await asyncio.sleep(seconds)
    return value


def test_bar_is_shown_then_completed_and_deleted_before_the_caller_answers(fake_client):
    async def main():
        chat = Chat(fake_client)
        assert await ui.with_progress(chat.ev, 'Thinking', work()) == 'ok'
        await chat.send_message(5, 'RESULT')
        assert [step for step, *_ in chat.log] == ['edit', 'edit', 'delete', 'send']
        assert chat.percents() == [10, 100]
    asyncio.run(main())


def test_work_starts_without_waiting_for_the_first_draw(fake_client):
    async def main():
        chat, started = Chat(fake_client, edit_delay=0.2), []

        async def job():
            started.append(len(chat.log))

        await ui.with_progress(chat.ev, 'Thinking', job())
        assert started == [0]
        assert chat.percents() == [10, 100] and not chat.bars_left()
    asyncio.run(main())


def test_timer_redraws_and_a_slow_task_keeps_moving(fake_client, monkeypatch):
    monkeypatch.setattr(ui, 'PROGRESS_EDIT', 0.05)
    monkeypatch.setitem(ui.PROGRESS_SECONDS, 'Thinking', 0.1)

    async def main():
        chat = Chat(fake_client)
        await ui.with_progress(chat.ev, 'Thinking', work(0.4))
        moving = chat.percents()[:-1]
        assert len(moving) >= 4 and moving == sorted(moving) and moving[-1] > 95
    asyncio.run(main())
    assert ui.estimate_pct(10 ** 6, 5) == 99


def test_a_stuck_edit_does_not_hold_up_the_result(fake_client, monkeypatch):
    monkeypatch.setattr(ui, 'EDIT_TIMEOUT', 0.05)

    async def main():
        chat = Chat(fake_client, edit_delay=30)   # Telegram making every edit wait
        began = asyncio.get_running_loop().time()
        await ui.with_progress(chat.ev, 'Thinking', work())
        assert asyncio.get_running_loop().time() - began < 1
        assert ('delete', 0, '') in chat.log
    asyncio.run(main())


def test_work_that_removes_the_bar_itself_leaves_no_second_bar(fake_client):
    async def main():
        chat = Chat(fake_client)

        async def job():
            await chat.ev.delete()
            await chat.send_message(5, 'FILE')

        await ui.with_progress(chat.ev, 'Downloading', job())
        await chat.ev.delete()
        assert chat.log[-1][2] == 'FILE' and not chat.bars_left()
    asyncio.run(main())


def test_nested_calls_share_one_bar(fake_client):
    async def main():
        chat = Chat(fake_client)

        async def job():
            await ui.with_progress(chat.ev, 'Searching', work(0.01))
            await ui.with_progress(chat.ev, 'Thinking', work(0.01))
            await ui.say(chat.ev, 'ANSWER')

        await ui.with_progress(chat.ev, 'Searching', job())
        assert not [s for s, *_ in chat.log[:-1] if s == 'send']
        assert list(chat.messages.values()) == ['ANSWER']
        assert chat.percents().count(100) == 1
    asyncio.run(main())


def test_new_bar_never_draws_over_a_posted_result(fake_client):
    async def main():
        chat = Chat(fake_client)
        await ui.say(chat.ev, 'first answer')
        bar = ui.Bar.of(chat.ev)
        await bar.result('second answer')
        await ui.with_progress(chat.ev, 'Thinking', work())
        assert chat.messages[0] == 'second answer' and not chat.bars_left()
    asyncio.run(main())


def test_stop_cancels_work_and_shows_stopped(fake_client):
    async def main():
        chat, stopped = Chat(fake_client), []

        async def job():
            try:
                await asyncio.sleep(30)
            finally:
                stopped.append(True)

        task = asyncio.ensure_future(ui.with_progress(chat.ev, 'Thinking', job()))
        await asyncio.sleep(0.02)
        task.cancel()
        await asyncio.wait({task})
        assert stopped == [True] and 'Cancelled' in chat.messages[0] and not chat.bars_left()
    asyncio.run(main())


def test_stop_removes_a_temporary_card(fake_client):
    async def main():
        chat = Chat(fake_client)
        task = asyncio.ensure_future(ui.say(chat.ev, 'temporary', 30))
        await asyncio.sleep(0.02)
        task.cancel()
        await asyncio.wait({task})
        assert not chat.messages
    asyncio.run(main())


def test_failure_never_shows_100(fake_client):
    async def main():
        chat = Chat(fake_client)

        async def job():
            raise ValueError('boom')

        try:
            await ui.with_progress(chat.ev, 'Thinking', job())
        except ValueError:
            await ui.say(chat.ev, 'Failed')
        assert 100 not in chat.percents() and list(chat.messages.values()) == ['Failed']
    asyncio.run(main())


def test_chart_is_sent_after_the_bar_is_gone(fake_client, tmp_path):
    from bot.charts import activity

    async def main():
        chat = Chat(fake_client)

        async def send_file(*_, **__):
            chat.log.append(('file', 0, ''))

        fake_client.send_file = send_file
        await ui.with_progress(chat.ev, 'Drawing chart', activity.send_chart(chat.ev, lambda path: path, 'c'))
        assert [s for s, *_ in chat.log][-2:] == ['delete', 'file']
    asyncio.run(main())


def test_a_failed_inner_stage_never_shows_100(fake_client):
    async def main():
        chat = Chat(fake_client)

        async def broken():
            raise ValueError('boom')

        async def job():
            try:
                await ui.with_progress(chat.ev, 'Thinking', broken())
            except ValueError:
                await ui.say(chat.ev, 'Failed')

        await ui.with_progress(chat.ev, 'Searching', job())
        assert 100 not in chat.percents() and list(chat.messages.values()) == ['Failed']
    asyncio.run(main())
