"""Group tools: scan sizes, flood-wait pacing, and the pause between actions."""
import asyncio
from types import SimpleNamespace


def test_pacing_spaces_writes_but_not_reads(isolated_config, monkeypatch):
    import time
    from telethon import TelegramClient
    from telethon.sessions import StringSession
    from bot.core import pacing

    class SendMessageRequest:
        pass

    class GetStateRequest:
        pass

    times = []

    async def fake_call(self, request, *args, **kwargs):
        times.append((type(request).__name__, time.monotonic()))

    monkeypatch.setattr(TelegramClient, '__call__', fake_call)
    isolated_config.CONFIG['flwait'] = 0.2
    isolated_config.CONFIG['flwait_mode'] = 'custom'   # strict spacing
    client = pacing.PacedClient(StringSession(), 1, 'x')

    async def run():
        await client(SendMessageRequest())
        await client(SendMessageRequest())
        await client(GetStateRequest())
        await client(GetStateRequest())

    asyncio.run(run())
    sends = [t for name, t in times if name == 'SendMessageRequest']
    reads = [t for name, t in times if name == 'GetStateRequest']
    assert sends[1] - sends[0] >= 0.19
    assert reads[1] - reads[0] < 0.1


def test_flwait_setting_is_used_by_tagall_pacing(isolated_config):
    from bot.chat import admin
    isolated_config.CONFIG['flwait'] = 6
    assert admin.pace() == 6.0


def test_flwait_parses_presets_and_numbers_only_in_range():
    from bot.chat import admin
    assert admin.parse_flwait('safe') == 3
    assert admin.parse_flwait('OFF') == 0
    assert admin.parse_flwait('2.5') == 2.5
    assert admin.parse_flwait('100') is None
    assert admin.parse_flwait('-1') is None
    assert admin.parse_flwait('soon') is None


def test_scan_size_clamps_to_one_through_ten_thousand():
    from bot.charts import activity
    def ev(arg):
        return SimpleNamespace(pattern_match=SimpleNamespace(group=lambda n: arg, re=SimpleNamespace(groups=1)))
    assert activity.scan_size(ev(''), 2000) == 2000
    assert activity.scan_size(ev('500'), 2000) == 500
    assert activity.scan_size(ev('10000'), 2000) == 10000
    assert activity.scan_size(ev('99999'), 2000) == 10000
    assert activity.scan_size(ev('0'), 2000) == 1


def test_normal_mode_lets_a_short_burst_through(isolated_config, monkeypatch):
    from bot.core import pacing
    slept = []

    async def sleep(seconds):
        slept.append(seconds)

    async def fake_call(self, request, *args, **kwargs):
        return None
    monkeypatch.setattr(pacing.TelegramClient, '__call__', fake_call)
    monkeypatch.setattr(pacing.asyncio, 'sleep', sleep)
    client = pacing.PacedClient.__new__(pacing.PacedClient)
    client._pace_lock, client._pace_next = None, 0.0

    class SendMessageRequest:
        pass

    async def run():
        for _ in range(pacing.BURST + 1):
            await client(SendMessageRequest())
    asyncio.run(run())
    assert len(slept) == 1 and 0 < slept[0] <= pacing.gap()
