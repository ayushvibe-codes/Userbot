"""Latency and speed: .ping, Telegram response time and internet speed."""
import time
import asyncio
import urllib.request
from telethon.tl import functions
from bot.core import settings, state, ui
from bot.commands.registry import Command


def speed():
    result, head = {}, {'User-Agent': 'Mozilla/5.0'}
    try:
        t = time.monotonic()
        req = urllib.request.Request('https://speed.cloudflare.com/__down?bytes=10000000', headers=head)
        with urllib.request.urlopen(req, timeout=20) as r:
            n = len(r.read())
        result['d'] = n * 8 / max(time.monotonic() - t, 1e-6) / 1e6
    except Exception:
        pass
    try:
        data = b'0' * 4000000
        t = time.monotonic()
        req = urllib.request.Request('https://speed.cloudflare.com/__up', data=data, headers=head)
        with urllib.request.urlopen(req, timeout=20) as r:
            r.read()
        result['u'] = len(data) * 8 / max(time.monotonic() - t, 1e-6) / 1e6
    except Exception:
        pass
    return result


def box(rows, foot):
    lines = [f'◈  {k:<8} ➜  {v}' for _, k, v in rows]
    body = '\n'.join(lines)
    return (f'<b>⚡ {ui.small("Telemetry")}</b> · <i>{foot}</i>\n'
            f'{ui.code_block(body)}')


async def ping(ev):
    up = int(time.time() - settings.START)
    rows = [['◈', 'Latency', '...'], ['↓', 'Download', '...'], ['↑', 'Upload', '...'],
            ['◷', 'Uptime', f'{up // 3600}h {up % 3600 // 60}m']]
    await ev.edit(box(rows, 'Pinging'), parse_mode='html')
    t = time.time()
    await state.client(functions.PingRequest(ping_id=int(t * 1000)))
    rows[0][2] = f'{(time.time() - t) * 1000:.0f} ms'
    await ev.edit(box(rows, 'Testing speed'), parse_mode='html')
    r = await asyncio.to_thread(speed)
    rows[1][2], rows[2][2] = (f'{r[k]:.1f} Mbps' if k in r else 'failed' for k in ('d', 'u'))
    await ui.say(ev, box(rows, 'Done'), settings.PING_DELETE)


async def telegram_ping_ms():
    t = time.time()
    await state.client(functions.PingRequest(ping_id=int(t * 1000)))
    return (time.time() - t) * 1000


COMMANDS = [
    Command(('ping',), ping, '.ping', 'latency and internet speed', 'Utilities', args=False),
]
