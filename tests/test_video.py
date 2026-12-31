""".vid: picks the right fal model, sends the MP4, cleans up, and reports failures. No network."""
import asyncio
import io
import os

import fal_client
import pytest
from PIL import Image

from bot.ai import videogen
from bot.core import ui


class Handle:
    def __init__(self, result=None, error=None, hang=False):
        self.result, self.error, self.hang, self.cancelled = result, error, hang, False
        self.waiting = None

    async def get(self):
        if self.waiting:
            self.waiting.set()
        if self.hang:
            await asyncio.Event().wait()
        if self.error:
            raise self.error
        return self.result

    async def cancel(self):
        self.cancelled = True


class Fal:
    def __init__(self, handle):
        self.handle, self.jobs, self.uploads = handle, [], []

    async def upload(self, data, content_type, file_name=None):
        self.uploads.append((data, content_type))
        return 'https://fal.example/source.jpg'

    async def submit(self, model, arguments, **kwargs):
        self.jobs.append((model, arguments))
        return self.handle


class Ev:
    chat_id, reply_to_msg_id = 1, None

    def __init__(self, reply=None):
        self.reply, self.shown, self.entities, self.deleted = reply, [], [], False

    async def get_reply_message(self):
        return self.reply

    async def edit(self, text, **kwargs):
        self.shown.append(text)
        self.entities = kwargs.get('formatting_entities') or []

    async def delete(self):
        self.deleted = True


def _jpeg(size):
    buf = io.BytesIO()
    Image.new('RGB', size, 'red').save(buf, 'JPEG')
    return buf.getvalue()


class Photo:
    photo, file = object(), None

    async def download_media(self, kind):
        return _jpeg((900, 1600))


@pytest.fixture
def fal(monkeypatch, no_delays):
    fake = Fal(Handle({'video': {'url': 'https://fal.example/out.mp4'}}))
    monkeypatch.setenv('FAL_KEY', 'id:secret')
    monkeypatch.setattr(videogen, '_fal', lambda key: fake)
    monkeypatch.setattr(videogen, 'download', lambda url: b'MP4DATA')
    monkeypatch.setattr(ui, 'arg_of', lambda ev: 'a fox runs')
    return fake


def test_text_to_video(fake_client, fal, monkeypatch, tmp_path):
    folder = tmp_path / 'work'
    monkeypatch.setattr(videogen.tempfile, 'mkdtemp', lambda: (folder.mkdir(), str(folder))[1])
    ev = Ev()
    asyncio.run(videogen.vid_cmd(ev))
    assert fal.jobs == [(videogen.TEXT_MODEL, {'prompt': 'a fox runs', 'duration': 6,
                                               'resolution': '1080p', 'generate_audio': True})]
    sent = fake_client.files[0]
    assert sent.file == b'MP4DATA' and sent.kwargs['supports_streaming']
    video = sent.kwargs['attributes'][0]
    assert (video.w, video.h, video.duration) == (1920, 1080, 6)
    assert ev.deleted and not os.path.exists(folder)


def test_reply_to_photo_animates_it(fake_client, fal):
    asyncio.run(videogen.vid_cmd(Ev(Photo())))
    model, arguments = fal.jobs[0]
    assert model == videogen.IMAGE_MODEL and arguments['image_url'].endswith('source.jpg')
    assert fal.uploads[0][1] == 'image/jpeg'
    video = fake_client.files[0].kwargs['attributes'][0]
    assert (video.w, video.h) == (900, 1600)      # portrait source stays portrait


@pytest.mark.parametrize('missing', ['prompt', 'key'])
def test_nothing_is_submitted_without_a_prompt_or_key(fake_client, fal, monkeypatch, missing):
    if missing == 'prompt':
        monkeypatch.setattr(ui, 'arg_of', lambda ev: '')
    else:
        monkeypatch.delenv('FAL_KEY')
    ev = Ev(Photo())
    asyncio.run(videogen.vid_cmd(ev))
    assert not fal.jobs and not fal.uploads and not fake_client.files
    assert ('FAL_KEY' if missing == 'key' else '.vid') in ev.shown[-1]


def test_api_error_is_readable(fake_client, fal):
    fal.handle.error = fal_client.FalClientHTTPError([{'msg': 'blocked <by> policy'}], 422, {}, None)
    ev = Ev()
    asyncio.run(videogen.vid_cmd(ev))
    assert 'HTTP 422: blocked <by> policy' in ev.shown[-1] and not fake_client.files


def test_failed_upload_keeps_the_link(fake_client, fal, monkeypatch):
    async def refuse(*args, **kwargs):
        raise RuntimeError('chat forbids video')
    monkeypatch.setattr(fake_client, 'send_file', refuse)
    ev = Ev()
    asyncio.run(videogen.vid_cmd(ev))
    card = fake_client.sent[-1].kwargs['formatting_entities']   # posted after the finished bar is deleted
    assert 'https://fal.example/out.mp4' in [getattr(e, 'url', None) for e in card]


def test_stop_cancels_the_fal_job(fal):
    fal.handle.hang = True

    async def scenario():
        fal.handle.waiting = asyncio.Event()
        task = asyncio.ensure_future(videogen.request_video('k', 'x'))
        await fal.handle.waiting.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(scenario())
    assert fal.handle.cancelled


def test_timeout_cancels_the_fal_job(fal, monkeypatch):
    fal.handle.hang = True
    monkeypatch.setattr(videogen, 'TIMEOUT', 0.01)
    with pytest.raises(videogen.VidError, match='cancelled'):
        asyncio.run(videogen.request_video('k', 'x'))
    assert fal.handle.cancelled
