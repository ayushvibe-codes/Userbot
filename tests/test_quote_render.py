"""Quote rendering and sticker output (task 10 adds the async ffmpeg path)."""
import asyncio
import io
import os
import re
import shutil
import stat
import time

import pytest
from PIL import Image

from bot.quotes import cmds, layout, webm
from bot.core import state
from bot.media import convert


class FakeUser:
    id = 1
    first_name = 'Ana'
    last_name = None
    title = None
    username = None
    emoji_status = None


class FakeMessage:
    id = 10
    sticker = gif = video = video_note = photo = document = media = action = None
    fwd_from = None
    is_reply = False
    entities = []
    message = raw_text = 'Hello from the test'

    async def get_sender(self):
        return FakeUser()


def test_render_draws_a_bubble_with_text():
    o = cmds.parse('')
    canvas, overlays = asyncio.run(layout.render(FakeMessage(), o, '/tmp'))
    assert canvas.mode == 'RGBA' and canvas.width > 100 and canvas.height > 40
    assert canvas.getchannel('A').getextrema()[1] == 255   # some pixels are opaque
    assert overlays == []


def test_quote_command_sends_one_sticker(fake_client, monkeypatch):
    state.SLOTS = asyncio.Semaphore(1)
    replied = FakeMessage()

    class Ev:
        chat_id = 7
        pattern_match = re.match(r'q(?:\s+(.*))?', 'q')

        async def get_reply_message(self):
            return replied

        async def edit(self, text, **kwargs):
            return None

        async def delete(self):
            return None

    asyncio.run(cmds.quote(Ev()))
    assert len(fake_client.files) == 1
    sent = fake_client.files[0].file
    assert len(sent) <= 512000
    assert Image.open(io.BytesIO(sent)).format == 'WEBP'


def test_webp_fits_sticker_limit():
    sticker = convert.encode_webp(Image.new('RGBA', (512, 512), (40, 90, 160, 255)))
    assert len(sticker.data) <= 512000 and not sticker.video


def _fake_ffmpeg(folder, seconds):
    path = folder / 'ffmpeg'
    path.write_text(f'#!/bin/sh\nsleep {seconds}\n')
    path.chmod(path.stat().st_mode | stat.S_IEXEC)
    return path


def test_slow_ffmpeg_is_stopped_and_does_not_block_the_loop(tmp_path, monkeypatch):
    _fake_ffmpeg(tmp_path, 5)
    monkeypatch.setenv('PATH', str(tmp_path) + os.pathsep + os.environ.get('PATH', ''))
    monkeypatch.setattr(webm, 'FFMPEG_RUN', 0.5)
    monkeypatch.setattr(webm, 'FFMPEG_BUDGET', 1)
    base = tmp_path / 'base.png'
    Image.new('RGBA', (64, 64)).save(base)
    gif = tmp_path / 'a.gif'
    Image.new('RGBA', (16, 16)).save(gif)
    ticks = []

    async def ticker():
        while True:
            ticks.append(time.monotonic())
            await asyncio.sleep(0.05)

    async def main():
        t = asyncio.create_task(ticker())
        started = time.monotonic()
        ok = await layout.make_webm(str(base), [(0, 0, 16, 16, str(gif), False)], str(tmp_path / 'o.webm'))
        elapsed = time.monotonic() - started
        t.cancel()
        return ok, elapsed

    ok, elapsed = asyncio.run(main())
    assert ok is False
    assert elapsed < 3, f'ffmpeg was not stopped in time ({elapsed:.1f}s)'
    assert len(ticks) >= 8, 'the event loop was blocked while ffmpeg ran'


@pytest.mark.skipif(shutil.which('ffmpeg') is None, reason='ffmpeg is not installed')
def test_real_ffmpeg_builds_a_small_webm(tmp_path):
    base = tmp_path / 'base.png'
    Image.new('RGBA', (200, 200), (20, 30, 60, 255)).save(base)
    frames = [Image.new('RGBA', (40, 40), c) for c in ((255, 0, 0, 255), (0, 255, 0, 255))]
    gif = tmp_path / 'a.gif'
    frames[0].save(gif, save_all=True, append_images=frames[1:], duration=100, loop=0)
    out = tmp_path / 'o.webm'
    ok = asyncio.run(layout.make_webm(str(base), [(10, 10, 40, 40, str(gif), True)], str(out)))
    assert ok is True
    assert out.exists() and out.stat().st_size <= 256000


def test_drawing_runs_off_the_event_loop(monkeypatch):
    """Quote drawing is CPU work: it must run in a worker thread, not on the event loop thread."""
    import threading
    where = {}
    real = layout.compose

    def spy(*args, **kwargs):
        where['thread'] = threading.current_thread()
        return real(*args, **kwargs)

    monkeypatch.setattr(layout, 'compose', spy)
    asyncio.run(layout.render(FakeMessage(), cmds.parse(''), '/tmp'))
    assert where['thread'] is not threading.main_thread()


def test_renders_never_draw_at_the_same_time(monkeypatch):
    """Fonts and caches are shared: two quotes rendering at once must take turns."""
    import threading
    import time
    active, peak, lock = [0], [0], threading.Lock()
    real = layout.compose

    def slow(*args, **kwargs):
        with lock:
            active[0] += 1
            peak[0] = max(peak[0], active[0])
        time.sleep(0.05)
        out = real(*args, **kwargs)
        with lock:
            active[0] -= 1
        return out

    monkeypatch.setattr(layout, 'compose', slow)

    async def both():
        await asyncio.gather(*(layout.render(FakeMessage(), cmds.parse(''), '/tmp') for _ in range(3)))

    asyncio.run(both())
    assert peak[0] == 1
