"""Import Telethon without aiohttp, which saves about 9 MB of RAM and a quarter of the startup time.

Telethon uses aiohttp only to download "web documents". It is loaded the first time that happens.
Import this module before anything imports telethon."""
import importlib
import sys


class _LazyAiohttp:
    def __getattr__(self, name):
        return getattr(importlib.import_module('aiohttp'), name)


if 'telethon' not in sys.modules and 'aiohttp' not in sys.modules:
    sys.modules['aiohttp'] = None            # makes Telethon's "import aiohttp" fail, which it allows for
    try:
        from telethon.client import downloads
    finally:
        del sys.modules['aiohttp']           # everything else can still import it
    downloads.aiohttp = _LazyAiohttp()
