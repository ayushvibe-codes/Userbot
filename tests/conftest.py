"""Shared test setup: a fake Telegram client, and config and data kept in a temporary folder.

Nothing here talks to Telegram or the network. The bot modules read DATA_DIR when they are
imported, so it is set before any bot import.
"""
import os
import pathlib
import sys
import tempfile
from types import SimpleNamespace

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ['DATA_DIR'] = tempfile.mkdtemp(prefix='userbot-tests-')
os.environ.pop('TG_SESSION', None)

import pytest  # noqa: E402

from bot.core import ui  # noqa: E402


class FakeClient:
    """Records what the bot would send. Handlers are kept so tests can check registration."""

    def __init__(self):
        self.handlers = []
        self.sent = []
        self.files = []
        self.disconnected = False

    def add_event_handler(self, callback, event):
        self.handlers.append((callback, event))

    async def send_message(self, chat, text=None, **kwargs):
        self.sent.append(SimpleNamespace(chat=chat, text=text, kwargs=kwargs))
        return SimpleNamespace(id=len(self.sent), chat_id=chat, text=text)

    async def send_file(self, chat, file, **kwargs):
        # Read the bytes now: the bot deletes its temporary folder when the command ends
        if isinstance(file, (list, tuple)):   # an album: one message with several files
            payload = [open(f, 'rb').read() if isinstance(f, str) else f.getvalue() for f in file]
        else:
            payload = open(file, 'rb').read() if isinstance(file, str) else file.getvalue()
        self.files.append(SimpleNamespace(chat=chat, file=payload, kwargs=kwargs))
        return SimpleNamespace(id=len(self.files))

    async def download_profile_photo(self, entity, file=None):
        return None   # no avatar: the renderer draws the initial instead

    async def get_peer_id(self, peer):
        return peer if isinstance(peer, int) else 1

    async def get_me(self):
        return SimpleNamespace(id=1, first_name='Tester')

    api = None   # a test can set this to answer requests

    async def __call__(self, request, *args, **kwargs):
        if self.api:
            return await self.api.call(request)
        return None   # e.g. PingRequest for .status

    async def connect(self):
        return None

    async def is_user_authorized(self):
        return True

    async def disconnect(self):
        self.disconnected = True

    async def run_until_disconnected(self):
        return None


@pytest.fixture
def fake_client(monkeypatch):
    from bot.core import state
    client = FakeClient()
    monkeypatch.setattr(state, 'client', client)
    return client


@pytest.fixture(autouse=True)
def isolated_config(tmp_path, monkeypatch):
    """Every test gets its own config.json and an empty in-memory config."""
    from bot.core import settings, system
    system._stopping.clear()          # shutdown runs once per process; each test starts fresh
    monkeypatch.setattr(settings, 'CFG', str(tmp_path / 'config.json'))
    monkeypatch.setattr(settings, 'CONFIG', {})
    return settings


@pytest.fixture
def no_delays(monkeypatch):
    """Cards stay on screen for seconds before they are removed: skip those waits. Opt in per file, because
    it patches asyncio.sleep for the test, and some tests rely on real sleeps."""
    async def instant(_):
        return None
    monkeypatch.setattr(ui.asyncio, 'sleep', instant)


@pytest.fixture(autouse=True)
def healthy_engines():
    """One test's failing engines must not be skipped in the next."""
    from bot.web import health
    health._fails.clear(); health._until.clear()


@pytest.fixture(autouse=True)
def no_bot_chat_wait(monkeypatch):
    """No image bot answers by chat in tests unless a test sets one up."""
    from bot.web import images
    for name in ('CHAT_SECONDS', 'CHAT_KEEP'):
        monkeypatch.setattr(images, name, 0)
    images._ASKED.clear()


@pytest.fixture(autouse=True)
def _no_live_pinterest(monkeypatch):
    """Tests never call the real Pinterest API."""
    from bot.web import images
    monkeypatch.setitem(images.CANDIDATES, 'Pinterest', lambda q: [])
