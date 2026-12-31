"""Activity: .active and .inactive member lists, and the .c charts (active, inactive, reports, growth, stickers, emoji, today)."""
import re
import html
import asyncio
import shutil
import tempfile
from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from telethon import types
from bot.core import pacing
from bot.charts import draw
from bot.core import settings, state, ui
from bot.commands.registry import Command


async def activity(ev, limit):
    seen = {}
    async for m in state.client.iter_messages(ev.chat_id, limit=limit, wait_time=pacing.scan_wait()):
        if not m.action and m.sender_id:
            seen[m.sender_id] = seen.get(m.sender_id, 0) + 1
    people = [u async for u in pacing.members(state.client, ev.chat_id) if not u.bot and not u.deleted]
    return seen, people


CHART_DEFAULT = 2000   # messages scanned by .active, .cactive and .creport unless a number is given


SILENT_DEFAULT = 3000  # messages scanned by .inactive and .cinactive unless a number is given


SCAN_MAX = 10000       # the most messages one command can scan


def scan_size(ev, default):
    """Messages to scan: the number typed after the command, from 1 to 10000, or the default."""
    arg = ui.arg_of(ev)
    return max(1, min(int(arg), SCAN_MAX)) if arg.isdecimal() else default


async def active_cmd(ev):
    if not await ui.group_only(ev):
        return
    n = scan_size(ev, CHART_DEFAULT)
    seen, people = await ui.with_progress(ev, 'Counting', activity(ev, n))
    top = sorted((u for u in people if u.id in seen), key=lambda u: seen[u.id], reverse=True)[:10]
    lines = [f'{i}. {html.escape(ui.display_name(u))}: {seen[u.id]}' for i, u in enumerate(top, 1)]
    await ui.say(ev, ui.card(f'Most active · last {n} messages', lines or ['None']), 45)


async def inactive_cmd(ev):
    if not await ui.group_only(ev):
        return
    n = scan_size(ev, SILENT_DEFAULT)
    seen, people = await ui.with_progress(ev, 'Counting', activity(ev, n))
    quiet = [u for u in people if u.id not in seen]
    lines = [f'✦ {html.escape(ui.display_name(u))}' for u in quiet[:30]]
    await ui.say(ev, ui.card(f'No post in last {n} messages: {len(quiet)}', lines or ['None']), 45)


async def send_chart(ev, make, caption):
    """Draw a chart off the event loop, send it as a standard compressed photo preview, and delete the command."""
    tmp = tempfile.mkdtemp()
    try:
        path = await asyncio.to_thread(make, tmp + '/chart.jpg')
        await ev.delete()   # the progress bar goes before the result
        await state.client.send_file(ev.chat_id, path, caption=caption, force_document=False)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


async def avatar_bytes(user):
    """The user's profile photo as bytes, or None when they have none or it cannot be fetched."""
    try:
        return await state.client.download_profile_photo(user, file=bytes)
    except Exception:
        return None


async def cactive_cmd(ev):
    """.cactive [n]: bar chart of the 10 most active members in the last n messages."""
    if not await ui.group_only(ev):
        return
    n = scan_size(ev, CHART_DEFAULT)

    async def job():
        seen, people = await activity(ev, n)
        top = sorted((u for u in people if u.id in seen), key=lambda u: seen[u.id], reverse=True)[:10]
        if not top:
            return await ui.say(ev, ui.card('No messages'), 5)
        names = [ui.display_name(u) for u in top]
        values = [seen[u.id] for u in top]
        if pacing.is_safe():                 # safe mode stays one at a time, to avoid flood limits
            avatars = [await avatar_bytes(u) for u in top]
        else:
            gate = asyncio.Semaphore(4)

            async def fetch(user):
                async with gate:
                    return await avatar_bytes(user)
            avatars = await asyncio.gather(*(fetch(u) for u in top))
        await send_chart(ev, lambda path: draw.bars(f'Most active · last {n} messages', names, values, path,
                                                     avatars=avatars, theme='active'),
                         f'Most active members, last {n} messages')
    await ui.with_progress(ev, 'Drawing chart', job())


async def cinactive_cmd(ev):
    """.cinactive [n]: how many members posted in the last n messages, and the silent ones listed."""
    if not await ui.group_only(ev):
        return
    n = scan_size(ev, SILENT_DEFAULT)

    async def job():
        seen, people = await activity(ev, n)
        quiet = [ui.display_name(u) for u in people if u.id not in seen]
        posted = len(people) - len(quiet)
        if not quiet:
            footer = ['Everyone posted recently']
        else:
            rows = [', '.join(quiet[i:i + 5]) for i in range(0, min(len(quiet), 30), 5)]
            rows[0] = 'Silent: ' + rows[0]
            footer = rows + ([f'and {len(quiet) - 30} more'] if len(quiet) > 30 else [])
        await send_chart(ev, lambda path: draw.bars(f'No post in last {n} messages', ['Posted', 'Silent'],
                                                     [posted, len(quiet)], path, footer=footer, theme='inactive'),
                         f'{len(quiet)} silent member(s) out of {len(people)}')
    await ui.with_progress(ev, 'Drawing chart', job())


async def creport_cmd(ev):
    """.creport [n]: messages per day over the last n messages (UTC), the 14 most recent days."""
    if not await ui.group_only(ev):
        return
    n = scan_size(ev, CHART_DEFAULT)

    async def job():
        days = Counter()
        async for m in state.client.iter_messages(ev.chat_id, limit=n, wait_time=pacing.scan_wait()):
            if m.date and not m.action:
                days[m.date.date()] += 1
        recent = sorted(days.items())[-14:]
        if not recent:
            return await ui.say(ev, ui.card('No messages'), 5)
        labels = [day.strftime('%m-%d') for day, _ in recent]
        values = [count for _, count in recent]
        await send_chart(ev, lambda path: draw.columns('Messages per day', labels, values, path,
                                                        note=f'UTC · last {n} messages · days without messages are left out',
                                                        theme='report'),
                         f'Messages per day, last {n} messages')
    await ui.with_progress(ev, 'Drawing chart', job())


JOIN_ACTIONS = (types.MessageActionChatAddUser, types.MessageActionChatJoinedByLink,
                types.MessageActionChatJoinedByRequest)


EMOJI_RUN = re.compile(r'[\U0001F000-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF]'
                       r'(?:\uFE0F|\u200D|[\U0001F3FB-\U0001F3FF]|[\U0001F000-\U0001FAFF\u2600-\u27BF])*')


def local_zone():
    """The time zone for .c today and .c growth: TIMEZONE in the environment, UTC when missing or unknown."""
    try:
        return ZoneInfo(settings.TIMEZONE)
    except Exception:
        return timezone.utc


async def media_thumb(msg):
    """Image bytes for a sticker message (its thumbnail), or None."""
    try:
        return await state.client.download_media(msg, bytes, thumb=-1)
    except Exception:
        return None


async def cgrowth_cmd(ev):
    """.c growth [n]: new members per day, counted from the join messages in the last n messages."""
    if not await ui.group_only(ev):
        return
    n = scan_size(ev, SILENT_DEFAULT)

    async def job():
        zone = local_zone()
        days = Counter()
        async for m in state.client.iter_messages(ev.chat_id, limit=n, wait_time=pacing.scan_wait()):
            if m.date and isinstance(m.action, JOIN_ACTIONS):
                days[m.date.astimezone(zone).date()] += 1
        recent = sorted(days.items())[-14:]
        if not recent:
            return await ui.say(ev, ui.card('No joins found', [f'No join messages in the last {n} messages']), 8)
        labels = [day.strftime('%d %b') for day, _ in recent]
        values = [count for _, count in recent]
        note = f'{getattr(zone, "key", "UTC")} · last {n} messages · {sum(values)} joins'
        await send_chart(ev, lambda path: draw.columns('New members per day', labels, values, path, note=note,
                                                        theme='growth'),
                         f'New members per day, last {n} messages')
    await ui.with_progress(ev, 'Drawing chart', job())


async def csticker_cmd(ev):
    """.c sticker [n]: the most used stickers in the last n messages, drawn as their thumbnails."""
    if not await ui.group_only(ev):
        return
    n = scan_size(ev, CHART_DEFAULT)

    async def job():
        counts, first = Counter(), {}
        async for m in state.client.iter_messages(ev.chat_id, limit=n, wait_time=pacing.scan_wait()):
            if m.sticker:
                counts[m.sticker.id] += 1
                first.setdefault(m.sticker.id, m)
        top = counts.most_common(8)
        if not top:
            return await ui.say(ev, ui.card('No stickers'), 5)
        thumbs = [await media_thumb(first[key]) for key, _ in top]
        labels = [(getattr(first[key].file, 'emoji', None) or '🙂') for key, _ in top]
        values = [count for _, count in top]
        await send_chart(ev, lambda path: draw.bars(f'Top stickers · last {n} messages', labels, values, path,
                                                     avatars=thumbs, round_images=False, theme='sticker'),
                         f'Top stickers, last {n} messages')
    await ui.with_progress(ev, 'Drawing chart', job())


async def cemoji_cmd(ev):
    """.c emoji [n]: the most used emoji in the last n messages."""
    if not await ui.group_only(ev):
        return
    n = scan_size(ev, CHART_DEFAULT)

    async def job():
        counts = Counter()
        async for m in state.client.iter_messages(ev.chat_id, limit=n, wait_time=pacing.scan_wait()):
            if m.raw_text:
                counts.update(EMOJI_RUN.findall(m.raw_text))
        top = counts.most_common(10)
        if not top:
            return await ui.say(ev, ui.card('No emoji found', [f'No emoji in the last {n} messages']), 6)
        labels = [emoji for emoji, _ in top]
        values = [count for _, count in top]
        await send_chart(ev, lambda path: draw.bars(f'Top emoji · last {n} messages', labels, values, path,
                                                     theme='emoji'),
                         f'Top emoji, last {n} messages')
    await ui.with_progress(ev, 'Drawing chart', job())


async def ctoday_cmd(ev):
    """.c today: messages sent today, per hour, and the busiest hour. Uses the TIMEZONE setting."""
    if not await ui.group_only(ev):
        return

    async def job():
        zone = local_zone()
        now = datetime.now(zone)
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        hours, total = [0] * 24, 0
        async for m in state.client.iter_messages(ev.chat_id, limit=10000, wait_time=pacing.scan_wait()):
            if not m.date:
                continue
            when = m.date.astimezone(zone)
            if when < midnight:
                break
            if m.action:
                continue
            hours[when.hour] += 1
            total += 1
        if not total:
            return await ui.say(ev, ui.card('No messages today'), 6)
        peak = max(range(24), key=lambda h: hours[h])
        bands = [('Night', 0, 6), ('Morning', 6, 12), ('Afternoon', 12, 18), ('Evening', 18, 24)]
        labels = [f'{name} {a:02d}–{b:02d}' for name, a, b in bands]
        counts = [sum(hours[a:b]) for _, a, b in bands]
        caption = (f'Today: {total} messages · busiest hour {peak:02d}:00–{(peak + 1) % 24:02d}:00 '
                   f'({hours[peak]} messages)')
        note = f'{getattr(zone, "key", "UTC")} · {now:%d %b %Y} · messages by time of day'
        await send_chart(ev, lambda path: draw.donut('Today', labels, counts, path, note=note,
                                                      center=(str(total), 'messages'), theme='today', hours=hours), caption)
    await ui.with_progress(ev, 'Drawing chart', job())


COMMANDS = [
    Command(('active',), active_cmd, '.active [n]', 'most active members (default 2000)', 'Activity and charts'),
    Command(('inactive',), inactive_cmd, '.inactive [n]', 'members with no recent post (default 3000)',
            'Activity and charts'),
    Command(('c active',), cactive_cmd, '.c active [n]', 'chart of the most active members, with photos',
            'Activity and charts'),
    Command(('c inactive',), cinactive_cmd, '.c inactive [n]', 'chart of posted vs silent members',
            'Activity and charts'),
    Command(('c report',), creport_cmd, '.c report [n]', 'chart of messages per day', 'Activity and charts'),
    Command(('c growth',), cgrowth_cmd, '.c growth [n]', 'chart of new members per day', 'Activity and charts'),
    Command(('c sticker',), csticker_cmd, '.c sticker [n]', 'chart of the most used stickers', 'Activity and charts'),
    Command(('c emoji',), cemoji_cmd, '.c emoji [n]', 'chart of the most used emoji', 'Activity and charts'),
    Command(('c today',), ctoday_cmd, '.c today', 'today: messages and the busiest hours', 'Activity and charts'),
]
