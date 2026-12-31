"""Regressions found in the code audit."""
import asyncio
import pathlib
import subprocess
import sys
from types import SimpleNamespace

from bot.chat import afk
from bot.core import settings
from bot.utilities import translate

ROOT = pathlib.Path(__file__).resolve().parents[1]


def test_log_channel_messages_do_not_end_afk(fake_client, monkeypatch):
    monkeypatch.setitem(settings.CONFIG, 'log_chat', -1001234)
    monkeypatch.setattr(afk, 'AFK', {'on': True, 'since': 0, 'seen': {}})
    asyncio.run(afk.afk_off(SimpleNamespace(raw_text='Ghostmode alert', chat_id=-1001234)))
    assert afk.AFK.get('on')


def test_mymemory_asks_for_autodetect(monkeypatch):
    seen = []

    def fake(req, timeout=None):
        seen.append(req.full_url)
        raise OSError('stop here')
    monkeypatch.setattr(translate.urllib.request, 'urlopen', fake)
    try:
        translate._mymemory('hola', 'en')
    except OSError:
        pass
    assert 'langpair=Autodetect%7Cen' in seen[0]


def test_startup_skips_aiohttp_but_web_documents_still_get_it():
    code = ('import sys; import q; assert "aiohttp" not in sys.modules; '
            'from telethon.client import downloads; assert downloads.aiohttp.ClientSession')
    subprocess.run([sys.executable, '-c', code], cwd=ROOT, check=True)
