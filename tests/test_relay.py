import asyncio
from types import SimpleNamespace

from bot.media import relay


def test_names_are_scrubbed():
    assert 'sky' not in relay.clean('Song - @SkyBeatzBot').lower()
    assert relay.clean('t.me/SkyBeatzBot', 'media') == 'media'


def test_failure_is_generic(fake_client, no_delays, monkeypatch, caplog):
    async def boom(*args, **kwargs):
        raise RuntimeError('SkyBeatzBot is unreachable')
    monkeypatch.setattr(fake_client, 'send_message', boom)
    shown = []

    async def edit(text, **kwargs):
        shown.append(text)

    async def delete():
        pass
    ev = SimpleNamespace(edit=edit, delete=delete, chat_id=5, reply_to_msg_id=None,
                         pattern_match=__import__('re').match(r'\.song (.*)', '.song abc'))
    asyncio.run(relay.song_cmd(ev))
    assert any('Please try again' in t for t in shown)
    assert 'skybeatz' not in (' '.join(shown) + caplog.text).lower()


def test_media_is_copied_with_title_link_and_no_download(fake_client):
    sent = {}

    async def send_file(chat, file, **kwargs):
        sent.update(file=file, **kwargs)

    fake_client.send_file = send_file   # no download_media on the fake: a download would fail
    msg = SimpleNamespace(media=object(), document=None, raw_text='Title: My <Video> @SkyBeatzBot',
                          entities=None, buttons=None, file=SimpleNamespace(title=None, name=None))
    caption = relay._caption([msg], 'https://youtu.be/abc')
    asyncio.run(relay._relay(SimpleNamespace(chat_id=5, reply_to_msg_id=None), msg, '/tmp', caption))
    assert sent['file'] is msg.media and sent['caption'] == 'My <Video>'
    kinds = {type(e).__name__ for e in sent['formatting_entities']}
    assert kinds == {'MessageEntityBlockquote', 'MessageEntityBold', 'MessageEntityTextUrl'}
