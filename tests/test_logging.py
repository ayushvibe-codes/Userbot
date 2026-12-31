"""Logging (task 7): stdout format, Saved Messages events, deduplication, rate limit, and redaction."""
import asyncio
import logging
import sys

from bot.core import botlog


def _error_record(message='Quote failed', task='.q', title='Quote error', exc=None):
    exc_info = None
    if exc is not None:
        try:
            raise exc
        except type(exc):
            exc_info = sys.exc_info()
    rec = logging.LogRecord('bot.quotes.cmds', logging.ERROR, __file__, 1, message, None, exc_info)
    rec.task, rec.title = task, title
    return rec


def _handler():
    return botlog.SavedHandler(enabled=True)


def test_error_event_is_one_copyable_block_with_the_required_parts():
    text = _handler().prepare(_error_record(exc=ValueError('bad input')))
    assert text.count('<pre>') == 1 and text.endswith('</pre>')
    assert text.startswith('<pre>⚠️ Quote error')
    for part in ('Task: .q', 'What happened: ', 'Error: ValueError: bad input', 'Where: ', 'Next step: '):
        assert part in text


def test_timestamp_is_utc_in_title():
    text = _handler().prepare(_error_record(exc=ValueError('x')))
    assert 'UTC\n' in text


def test_known_exception_gets_plain_explanation():
    class FloodWaitError(Exception):
        pass
    text = _handler().prepare(_error_record(exc=FloodWaitError('wait 30 seconds')))
    assert 'Telegram asked the bot to slow down' in text


def test_repeated_error_is_sent_once_then_counted():
    h = _handler()
    first = h.prepare(_error_record(exc=ValueError('same')), now=1000)
    repeat = h.prepare(_error_record(exc=ValueError('same')), now=1005)
    assert first and repeat is None
    later = h.prepare(_error_record(exc=ValueError('same')), now=1000 + botlog.DEDUP_SECONDS + 1)
    assert later and 'Same error 1 more time' in later


def test_rate_limit_caps_messages_per_minute():
    h = _handler()
    sent = [h.prepare(_error_record(message=f'err {i}', exc=ValueError(f'v{i}')), now=2000) for i in range(20)]
    assert sum(1 for s in sent if s) == botlog.MAX_PER_MINUTE


def test_start_and_stop_are_sent_and_nothing_else_is_informational():
    h = _handler()
    start = logging.LogRecord('bot.main', logging.INFO, __file__, 1, 'Userbot started', None, None)
    start.notify, start.title, start.lines, start.icon = True, 'Userbot started', ['Commands: 66'], '🟢'
    text = h.prepare(start)
    assert text.startswith('<pre>🟢 Userbot started') and 'Commands: 66' in text
    info = logging.LogRecord('bot.fonts', logging.INFO, __file__, 1, 'Downloading 37 font files', None, None)
    warning = logging.LogRecord('bot.net', logging.WARNING, __file__, 1, 'Download failed', None, None)
    assert not h.wanted(info) and not h.wanted(warning)


def test_secrets_are_redacted_from_message_and_traceback(monkeypatch):
    monkeypatch.setenv('GEMINI_KEYS', 'p1=AIzaSyTESTKEY000000000000000000000000000')
    monkeypatch.setenv('TG_SESSION', '1' + 'A' * 200)
    key = 'AIzaSyTESTKEY000000000000000000000000000'
    text = _handler().prepare(_error_record(exc=ValueError(f'rejected key {key}')))
    assert key not in text and '[secret]' in text
    assert 'A' * 150 not in text


def test_api_hash_and_addkey_values_are_redacted():
    from bot.core import settings
    settings.CONFIG['keys'] = {'groq': ['gsk_' + 'x' * 30]}
    settings.CONFIG['hash'] = 'deadbeefdeadbeefdeadbeefdeadbeef'
    text = _handler().prepare(_error_record(exc=ValueError('hash deadbeefdeadbeefdeadbeefdeadbeef')))
    assert 'deadbeefdeadbeef' not in text


def test_disabled_saved_logs_send_nothing(monkeypatch):
    monkeypatch.setenv('SAVED_LOGS', 'off')
    assert botlog.saved_enabled() is False
    monkeypatch.delenv('SAVED_LOGS')
    assert botlog.saved_enabled() is True


def test_events_are_delivered_through_the_client(monkeypatch):
    sent = []

    async def sender(text):
        sent.append(text)

    async def main():
        h = botlog.SavedHandler(enabled=True)
        h.emit(_error_record(exc=ValueError('before attach')))   # queued until the client is ready
        h.attach(asyncio.get_running_loop(), sender)
        h.emit(_error_record(message='after attach', exc=KeyError('k')))
        await h.drain(2)
        await asyncio.sleep(0.05)

    asyncio.run(main())
    assert len(sent) == 2 and 'before attach' in sent[0]


def test_stdout_line_format():
    record = logging.LogRecord('bot.test', logging.INFO, __file__, 1, 'hello world', None, None)
    line = botlog.stdout_formatter().format(record)
    stamp, level, name, message = line.split(None, 3)
    assert stamp.endswith('Z') and 'T' in stamp
    assert level == 'INFO' and name == 'bot.test:' and message == 'hello world'


def test_telethon_reconnect_noise_stays_in_the_console():
    def record(coro):
        message = f"Task was destroyed but it is pending!\ntask: <Task pending name='Task-47' coro=<{coro}() running>>"
        return logging.LogRecord('asyncio', logging.ERROR, __file__, 1, message, None, None)

    h = botlog.SavedHandler(enabled=True)
    h.emit(record('Connection._send_loop'))
    assert not h.pending and h.errors == 0
    h.emit(record('cmds.quote'))               # the bot's own lost tasks are still reported
    assert len(h.pending) == 1
