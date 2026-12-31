""".addlogs picks a private channel for logs; .mmf takes #colours without eating caption words."""
import asyncio
from types import SimpleNamespace

from bot.chat import logchannel
from bot.core import logchat
from bot.media import mmf


def _channel(**kw):
    return SimpleNamespace(**{'broadcast': True, 'username': None, 'creator': True, **kw})


def test_only_private_channels_you_can_post_in():
    assert logchannel._problem(_channel()) is None
    assert 'public' in logchannel._problem(_channel(username='news'))
    assert 'not a channel' in logchannel._problem(_channel(broadcast=False))
    assert 'cannot post' in logchannel._problem(_channel(creator=False))


def test_logs_go_to_the_channel_and_fall_back_to_saved(fake_client, isolated_config):
    isolated_config.CONFIG['log_chat'] = -1001
    asyncio.run(logchat.send('send_message', 'hi'))
    assert fake_client.sent[-1].chat == -1001

    real = fake_client.send_message

    async def broken(chat, *args, **kwargs):
        if chat != 'me':
            raise RuntimeError('gone')
        return await real(chat, *args, **kwargs)
    fake_client.send_message = broken
    asyncio.run(logchat.send('send_message', 'hi'))
    assert fake_client.sent[-1].chat == 'me'


def test_colours():
    assert mmf.parse_args('#red hello') == ('l', '', 'HELLO', '#red')
    assert mmf.parse_args('h #Blue hi') == ('h', 'HI', '', '#blue')
    assert mmf.parse_args('red flag') == ('l', '', 'RED FLAG', '#white')
    assert mmf.parse_args('#black hi') == ('l', '', 'HI', '#black')
    assert mmf.parse_args('b hi') == ('l', '', 'B HI', '#white')
    for colour in mmf.COLORS:
        assert mmf.make_overlay(200, 200, 'l', '', 'A', colour).getbbox()
