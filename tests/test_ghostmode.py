"""Ghost mode keeps files, stickers included, and sends them again when the message is deleted."""
import asyncio
from types import SimpleNamespace

import pytest

from bot.chat import ghostmode


def _event(kind, ttl=None):
    async def download_media(file):
        with open(file + 'f.bin', 'wb') as f:
            f.write(b'data')
        return file + 'f.bin'

    async def get_sender():
        return None

    file = SimpleNamespace(id=5, attributes=[])
    parts = {'document': file, kind: file if kind in ('photo', 'document') else True}
    msg = SimpleNamespace(media=SimpleNamespace(ttl_seconds=ttl), download_media=download_media, **parts)
    return SimpleNamespace(id=9, chat_id=2, sender_id=2, is_private=True, out=False, raw_text='',
                           message=msg, get_sender=get_sender)


@pytest.mark.parametrize('kind', ['sticker', 'gif', 'video_note', 'video', 'voice', 'audio', 'photo', 'document'])
def test_deleted_media_is_sent_again(kind, fake_client, isolated_config):
    isolated_config.CONFIG['ghostmode'] = True
    ghostmode.clear()

    async def run():
        await ghostmode.track_dm(_event(kind))
        await ghostmode.on_dm_delete(SimpleNamespace(deleted_ids=[9], chat_id=None))

    asyncio.run(run())
    assert [f.file for f in fake_client.files] == [b'data']


def test_view_once_media_is_not_saved(fake_client, isolated_config):
    isolated_config.CONFIG['ghostmode'] = True
    ghostmode.clear()

    async def run():
        await ghostmode.track_dm(_event('photo', ttl=10))
        await ghostmode.on_dm_delete(SimpleNamespace(deleted_ids=[9], chat_id=None))

    asyncio.run(run())
    assert fake_client.files == [] and len(fake_client.sent) == 1


def test_channel_deletion_keeps_the_cached_dm(fake_client, isolated_config):
    isolated_config.CONFIG['ghostmode'] = True
    ghostmode.clear()

    async def run():
        await ghostmode.track_dm(_event('sticker'))
        await ghostmode.on_dm_delete(SimpleNamespace(deleted_ids=[9], chat_id=-100))
        await ghostmode.on_dm_delete(SimpleNamespace(deleted_ids=[9], chat_id=None))

    asyncio.run(run())
    assert len(fake_client.files) == 1
