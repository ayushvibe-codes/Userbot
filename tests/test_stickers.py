"""Stickers: .q and .mmf output, .setpack, .autopack, .kang, and pack creation and additions."""
import asyncio
import io
import json
import logging
import re
import shutil
import subprocess
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from PIL import Image
from telethon.tl import types

import q
from bot.commands import guide, registry
from bot.core import settings, state, ui
from bot.media import convert, mmf, stickers
from bot.quotes import cmds

needs_ffmpeg = pytest.mark.skipif(not shutil.which('ffmpeg'), reason='ffmpeg is not installed')


def rpc(name):
    """An error with the class name Telethon gives this Telegram error."""
    return type(name, (Exception,), {})()


class Api:
    """Telegram's sticker requests: records their names, and fails the ones listed in `errors`."""

    def __init__(self, client, errors=None):
        self.log, self.requests, self.errors = [], [], errors or {}
        client.upload_file = self.upload_file
        client.api = self

    async def upload_file(self, file):
        return file.name

    async def call(self, request):
        name = type(request).__name__.removesuffix('Request')
        self.log.append(name)
        self.requests.append(request)
        if name in self.errors:
            raise self.errors[name]
        return SimpleNamespace(document='doc')


@pytest.fixture(autouse=True)
def plain_documents(monkeypatch):
    monkeypatch.setattr(stickers.utils, 'get_input_document', lambda d: d)


def png(size=(300, 200), mode='RGB'):
    out = io.BytesIO()
    Image.new(mode, size, (200, 80, 40)).save(out, 'PNG')
    return out.getvalue()


def media(**kwargs):
    base = dict(id=11, media=True, photo=None, sticker=None, gif=None, video=None, document=None, file=None)
    return SimpleNamespace(**{**base, **kwargs})


def event(text, reply=None):
    return SimpleNamespace(chat_id=7, id=50, raw_text=text,
                           pattern_match=re.match(r'(?is)^\.\w+(?:\s+(.*))?$', text),
                           get_reply_message=AsyncMock(return_value=reply), edit=AsyncMock(), delete=AsyncMock())


async def run(command, ev):
    """Run a command, then let its background pack additions finish."""
    state.SLOTS = asyncio.Semaphore(2)
    await command(ev)
    await asyncio.gather(*state.BACKGROUND)


@pytest.fixture
def client(fake_client, monkeypatch):
    monkeypatch.setattr(stickers, 'NOTICE_SECONDS', 0)
    async def download(msg, file=None):
        return png()
    fake_client.download_media = download
    return fake_client


def assert_sticker(sent, video=False):
    kwargs = sent.kwargs
    assert kwargs['force_document'] is False
    assert kwargs['mime_type'] == ('video/webm' if video else 'image/webp')
    assert kwargs['nosound_video'] is (True if video else None)
    assert any(isinstance(a, types.DocumentAttributeSticker) for a in kwargs['attributes'])


# ---------------------------------------------------------------- conversion

@pytest.mark.parametrize('size', [(1200, 600), (100, 50), (90, 700)])
def test_static_stickers_have_a_512_side_and_keep_transparency(size):
    art = Image.new('RGBA', size, (0, 0, 0, 0))
    src = io.BytesIO()
    art.save(src, 'PNG')
    sticker = convert.still_sticker(src.getvalue())
    with Image.open(io.BytesIO(sticker.data)) as im:
        assert im.format == 'WEBP' and max(im.size) == 512
        assert im.convert('RGBA').getchannel('A').getextrema() == (0, 0)


@needs_ffmpeg
def test_video_sticker_meets_telegram_limits(tmp_path):
    src = str(tmp_path / 'in.mp4')
    subprocess.run(['ffmpeg', '-v', 'error', '-f', 'lavfi', '-i', 'testsrc=s=320x240:r=60:d=4',
                    '-pix_fmt', 'yuv420p', src], check=True)
    sticker = asyncio.run(convert.video_sticker(src, str(tmp_path), lambda w, h: mmf.make_overlay(w, h, 'l', '', 'HI')))
    out = tmp_path / 'sticker.webm'
    info = json.loads(subprocess.check_output(['ffprobe', '-v', 'error', '-show_streams', '-show_format',
                                               '-of', 'json', str(out)]))
    video, = info['streams']                              # no audio stream
    assert (video['codec_name'], video['width'], video['height']) == ('vp9', 512, 384)
    assert video['avg_frame_rate'] == '30/1' and float(info['format']['duration']) <= 3
    assert sticker.video and len(sticker.data) <= 256000


def test_a_sticker_is_kept_without_re_encoding(fake_client):
    original = convert.encode_webp(Image.new('RGBA', (512, 300))).data

    async def download(msg, file=None):
        return original
    fake_client.download_media = download
    reply = media(sticker=True, file=SimpleNamespace(mime_type='image/webp'))
    assert asyncio.run(convert.from_message(reply)).data == original


# ---------------------------------------------------------------- .q and .mmf

class Quoted:
    id = 10
    sticker = gif = video = video_note = photo = document = media = action = fwd_from = None
    is_reply = False
    entities = []
    message = raw_text = 'Hello'

    async def get_sender(self):
        return SimpleNamespace(id=1, first_name='Ana', last_name=None, title=None, username=None, emoji_status=None)


@pytest.mark.parametrize('command, ev', [
    (cmds.quote, lambda: event('.q', Quoted())),
    (cmds.quote, lambda: event('.q png', Quoted())),          # no image-file output any more
    (mmf.mmf_cmd, lambda: event('.mmf hello', media(photo=True))),
])
def test_q_and_mmf_send_one_sticker_and_nothing_else(client, command, ev):
    asyncio.run(run(command, ev()))                            # .autopack is off by default
    sent, = client.files
    assert_sticker(sent)
    assert not client.sent


@pytest.mark.parametrize('command, ev, emoji', [
    (cmds.quote, lambda: event('.q', Quoted()), '💬'),
    (mmf.mmf_cmd, lambda: event('.mmf hello', media(photo=True)), '🔥'),
])
def test_autopack_adds_and_links_the_saved_pack(client, command, ev, emoji):
    settings.CONFIG.update(pack='MyPack', autopack=True)
    api = Api(client)
    ev = ev()
    asyncio.run(run(command, ev))
    assert api.log[-2:] == ['UploadMedia', 'AddStickerToSet']
    assert api.requests[-1].stickerset.short_name == 'MyPack' and api.requests[-1].sticker.emoji == emoji
    assert len(client.files) == 1
    notice, = client.sent
    assert 'Added to' in notice.text and notice.kwargs['link_preview'] is True


def test_a_video_meme_goes_out_and_into_the_pack_as_webm(client, monkeypatch):
    settings.CONFIG.update(pack='MyPack', autopack=True)
    api = Api(client)

    async def fake_convert(msg, overlay=None):
        return convert.Sticker(b'webm', 512, 512, video=True)
    monkeypatch.setattr(convert, 'from_message', fake_convert)
    asyncio.run(run(mmf.mmf_cmd, event('.mmf hello', media(gif=True))))
    assert_sticker(client.files[0], video=True)
    upload = next(r for r in api.requests if type(r).__name__ == 'UploadMediaRequest')
    assert upload.media.mime_type == 'video/webm' and upload.media.file == 'sticker.webm'


def test_a_slow_pack_addition_does_not_delay_the_sticker(client):
    settings.CONFIG.update(pack='MyPack', autopack=True)

    async def stuck(file):
        await asyncio.Event().wait()
    client.upload_file = stuck

    async def main():
        state.SLOTS = asyncio.Semaphore(1)
        await asyncio.wait_for(mmf.mmf_cmd(event('.mmf hello', media(photo=True))), 5)
        assert client.files and state.BACKGROUND
        for task in list(state.BACKGROUND):
            task.cancel()
    asyncio.run(main())


def test_a_failed_addition_is_only_logged(client, caplog):
    settings.CONFIG.update(pack='MyPack', autopack=True)
    Api(client, {'AddStickerToSet': rpc('StickerVideoBigError')})
    ev = event('.mmf hello', media(photo=True))
    with caplog.at_level(logging.ERROR):
        asyncio.run(run(mmf.mmf_cmd, ev))
    assert len(client.files) == 1 and len(client.sent) == 1
    assert 'not added to the pack' in caplog.text


def test_additions_run_one_at_a_time(fake_client):
    active, peak = [0], [0]
    Api(fake_client)

    async def slow(file):
        active[0] += 1
        peak[0] = max(peak[0], active[0])
        await asyncio.sleep(0.005)
        active[0] -= 1
        return file.name
    fake_client.upload_file = slow

    async def main():
        sticker = convert.Sticker(b'x', 512, 512)
        await asyncio.gather(*(stickers.add_to_pack(sticker, '🔥', 'MyPack') for _ in range(3)))
    asyncio.run(main())
    assert peak[0] == 1


# ---------------------------------------------------------------- packs and commands

def test_a_missing_pack_is_created_and_installed(fake_client):
    api = Api(fake_client, {'AddStickerToSet': rpc('StickersetInvalidError')})
    asyncio.run(stickers.add_to_pack(convert.Sticker(b'x', 512, 512), '🔥', 'NewPack'))
    assert api.log == ['UploadMedia', 'AddStickerToSet', 'CreateStickerSet', 'InstallStickerSet']
    assert api.requests[2].short_name == 'NewPack' and len(api.requests[2].stickers) == 1


@pytest.mark.parametrize('pack, errors, message', [
    ('Memes_by_SomeBot', {'AddStickerToSet': rpc('StickersetInvalidError')}, 'which a bot made'),
    ('Full', {'AddStickerToSet': rpc('StickersTooMuchError')}, 'is full'),
    ('Taken', {'AddStickerToSet': rpc('StickersetInvalidError'),
               'CreateStickerSet': rpc('PackShortNameOccupiedError')}, 'someone else'),
])
def test_pack_errors_say_what_to_do(fake_client, pack, errors, message):
    Api(fake_client, errors)
    with pytest.raises(ValueError, match=message):
        asyncio.run(stickers.add_to_pack(convert.Sticker(b'x', 512, 512), '🔥', pack))


def test_kang_shows_progress_then_links_the_default_pack(client, no_delays):
    api = Api(client)
    ev = event('.kang 😂', media(photo=True))
    asyncio.run(run(stickers.kang_cmd, ev))
    assert api.log == ['UploadMedia', 'AddStickerToSet']
    bar = ev._bar
    edits = bar.edit_command.await_args_list
    assert '10%' in edits[0].args[0] and '100%' in edits[-1].args[0]
    assert bar.delete_command.await_count == 1            # the finished bar is deleted
    result = client.sent[-1]                              # and the card is posted as a new message
    assert result.kwargs['link_preview'] is True
    assert any(settings.DEFAULT_PACK in str(getattr(e, 'url', '')) for e in result.kwargs['formatting_entities'])
    assert not client.files


def test_kang_rejects_a_word_instead_of_an_emoji(client, monkeypatch):
    say = AsyncMock()
    monkeypatch.setattr(ui, 'say', say)
    ev = event('.kang funny', media(photo=True))
    asyncio.run(run(stickers.kang_cmd, ev))
    say.assert_awaited_once()
    ev.delete.assert_not_awaited()


@pytest.mark.parametrize('text, value', [('.setpack https://t.me/addstickers/MyPack', 'MyPack'),
                                         ('.setpack MyPack', 'MyPack'), ('.setpack !!', None)])
def test_setpack(fake_client, monkeypatch, text, value):
    monkeypatch.setattr(ui, 'say', AsyncMock())
    asyncio.run(stickers.setpack_cmd(event(text)))
    assert settings.CONFIG.get('pack') == value


def test_autopack_is_off_by_default_and_toggles(fake_client, monkeypatch):
    monkeypatch.setattr(ui, 'say', AsyncMock())
    assert settings.validate({})[0]['autopack'] is False
    for text, value in (('.autopack on', True), ('.autopack maybe', True), ('.autopack off', False)):
        asyncio.run(stickers.autopack_cmd(event(text)))
        assert settings.CONFIG['autopack'] is value
        assert settings.load_cfg()['autopack'] is value


def test_autopack_is_listed_and_pack_is_gone(fake_client):
    q.register(fake_client)
    patterns = [e.pattern for _, e in fake_client.handlers if getattr(e, 'pattern', None)]
    assert any(p('.autopack on') for p in patterns)
    assert not any(p('.pack') for p in patterns)
    assert registry.find('pack') is None
    assert '.autopack' in guide.build() and '<code>.pack</code>' not in guide.build()


def test_the_default_pack_is_set_from_the_start(fake_client):
    assert settings.validate({})[0]['pack'] == 'MemesByUserBot'
    assert settings.validate({'pack': None})[0]['pack'] == 'MemesByUserBot'
    assert settings.validate({'pack': 'Mine'})[0]['pack'] == 'Mine'
