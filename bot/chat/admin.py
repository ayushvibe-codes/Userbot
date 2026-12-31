"""Group administration: pins, purge, locks, slow mode, admin list, audit log, tag-all, flood-wait pacing, and .purgeme."""
import re
import html
import asyncio
import copy
import time
import functools
from telethon import types, utils
from telethon.errors import FloodWaitError
from telethon.tl import functions
from bot.chat import groupstats
from bot.core import pacing, settings, state, ui
from bot.core.progress import Progress
from bot.moderation import mass
from bot.commands.registry import Command


async def admins_cmd(ev):
    if ev.is_private:
        return await ui.say(ev, ui.card('Groups only'), 4)
    admins = await state.client.get_participants(ev.chat_id, filter=types.ChannelParticipantsAdmins)
    names = [f'✦ {html.escape(ui.display_name(a))}' for a in admins if not a.bot]
    await ui.say(ev, ui.card('Admins', names or ['None']), 30)


async def ginfo_cmd(ev):
    """.ginfo: the group's name (linked when possible), ID and membership breakdown."""
    if not await ui.group_only(ev):
        return

    async def job():
        chat = await ev.get_chat()
        link = await groupstats.group_link(chat)
        stats = await groupstats.member_stats(ev.chat_id)
        await ui.say(ev, ginfo_card(ui.display_name(chat), ev.chat_id, link, stats), 60)
    await ui.with_progress(ev, 'Counting', job())


def ginfo_card(name, chat_id, link, stats):
    name = html.escape(name)
    if link:
        name = f'<a href="{html.escape(link)}">{name}</a>'
    bar = '━' * 18
    rows = [('👥', 'ᴛᴏᴛᴀʟ', 'total'), ('👑', 'ᴀᴅᴍɪɴꜱ', 'admins'), ('🤖', 'ʙᴏᴛꜱ', 'bots'),
            ('👤', 'ᴍᴇᴍʙᴇʀꜱ', 'members'), ('🧟', 'ᴅᴇʟᴇᴛᴇᴅ', 'deleted')]
    block = [bar, '📊 ᴍᴇᴍʙᴇʀꜱʜɪᴘ ꜱᴛᴀᴛꜱ', '',
             *(f'{icon} {label}: {stats[key]:02d}' for icon, label, key in rows), '', bar]
    out = ['<b>👥 ɢʀᴏᴜᴘ ɪɴꜰᴏ</b>', '', f'🏷 ɴᴀᴍᴇ: {name}', f'🆔 ɪᴅ: <code>{chat_id}</code>', '',
           ui.code_block('\n'.join(block))]
    if stats['listed'] < stats['total']:
        out.append(f'<i>Breakdown covers the {stats["listed"]} accounts Telegram listed</i>')
    return '\n'.join(out)


async def pin_cmd(ev):
    reply = await ev.get_reply_message()
    if not reply:
        return await ui.say(ev, ui.card('Reply to a message'), 4)
    await state.client.pin_message(ev.chat_id, reply.id)
    await ui.say(ev, ui.card('Pinned'), 3)


async def unpin_cmd(ev):
    reply = await ev.get_reply_message()
    if not reply:
        return await ui.say(ev, ui.card('Reply to the pinned message'), 4)
    await state.client.unpin_message(ev.chat_id, reply.id)
    await ui.say(ev, ui.card('Unpinned'), 3)


async def del_cmd(ev):
    reply = await ev.get_reply_message()
    await ev.delete()
    if reply:
        await reply.delete()


async def purge_cmd(ev):
    reply = await ev.get_reply_message()
    if not reply:
        return await ui.say(ev, ui.card('Reply to the first message'), 4)
    ids = []
    async for m in state.client.iter_messages(ev.chat_id, min_id=reply.id - 1, limit=settings.PURGE_LIMIT + 1):
        ids.append(m.id)
    if len(ids) > settings.PURGE_LIMIT:
        return await ui.say(ev, ui.card('Too many messages', [f'Limit is {settings.PURGE_LIMIT}']), 5)
    command = getattr(ev, 'id', None)
    others = [i for i in ids if i != command]   # the command shows the progress, then goes
    async with Progress(ev, 'Purging', len(others)) as bar:
        if others:
            await bar.delete(ev.chat_id, others)
        await _finish_delete(bar, stopped=False)


async def _finish_delete(bar, stopped):
    """A clean purge ends at 100% and disappears. Anything else leaves a short card saying what happened."""
    ok = not stopped and not bar.blocked and (bar.done or not bar.failed)
    lines = [f'✅ {ui.kv("Deleted", bar.done)}']
    if bar.failed:
        lines.append(f'⚠️ {ui.kv("Failed", bar.failed)}')
    if bar.skipped:
        lines.append(f'⏭ {ui.kv("Skipped", bar.skipped)}')
    await bar.finish('Purge finished' if ok else 'Stopped', lines, complete=bool(ok),
                     seconds=0 if ok and not bar.failed else 6)


LOCKS = {'all': ('send_messages',),
         'media': ('send_media', 'send_photos', 'send_videos', 'send_roundvideos', 'send_audios',
                   'send_voices', 'send_docs'),
         'stickers': ('send_stickers', 'send_gifs'), 'links': ('embed_links',), 'polls': ('send_polls',),
         'invite': ('invite_users',), 'pin': ('pin_messages',), 'info': ('change_info',)}


async def set_lock(ev, locked):
    if not await ui.group_only(ev):
        return
    what = ui.arg_of(ev).lower() or 'all'
    if what not in LOCKS:
        return await ui.say(ev, ui.card('Usage', ['<code>.lock all</code>', 'Options: ' + ', '.join(LOCKS)]), 8)
    chat = await state.client.get_entity(ev.chat_id)
    old = getattr(chat, 'default_banned_rights', None)
    flags = old.to_dict() if old else {}
    flags.pop('_', None)
    flags.pop('until_date', None)
    flags.pop('flags', None)
    for flag in LOCKS[what]:
        flags[flag] = locked
    try:
        await state.client(functions.messages.EditChatDefaultBannedRightsRequest(
            peer=ev.chat_id, banned_rights=types.ChatBannedRights(until_date=None, **flags)))
    except Exception as e:
        return await ui.say(ev, ui.card('Failed', [html.escape(str(e))]), 8)
    await ui.say(ev, ui.card('Locked' if locked else 'Unlocked', [f'Permission: {what}']))


async def lock_cmd(ev):
    await set_lock(ev, True)


async def unlock_cmd(ev):
    await set_lock(ev, False)


async def slow_cmd(ev):
    if not await ui.group_only(ev):
        return
    arg = ui.arg_of(ev).lower()
    times = {'off': 0, '0': 0, '10s': 10, '30s': 30, '1m': 60, '5m': 300, '15m': 900, '1h': 3600}
    if arg not in times:
        return await ui.say(ev, ui.card('Usage', ['<code>.slow 30s</code>', 'Options: 10s, 30s, 1m, 5m, 15m, 1h, off']), 8)
    try:
        await state.client(functions.channels.ToggleSlowModeRequest(channel=ev.chat_id, seconds=times[arg]))
    except Exception as e:
        return await ui.say(ev, ui.card('Failed', [html.escape(str(e))]), 8)
    await ui.say(ev, ui.card('Slow mode', [f'Interval: {arg}']), 5)


async def audit_cmd(ev):
    if not await ui.group_only(ev):
        return
    lines = []
    try:
        async for e in state.client.iter_admin_log(ev.chat_id, limit=15):
            who = ui.display_name(e.user) if e.user else str(e.user_id)
            what = type(e.action).__name__.replace('ChannelAdminLogEventAction', '')
            what = re.sub(r'(?<!^)(?=[A-Z])', ' ', what).lower()
            lines.append(f'✦ {e.date:%d %b %H:%M} UTC {html.escape(who)}: {what}')
    except Exception as e:
        return await ui.say(ev, ui.card('Failed', [html.escape(str(e))]), 8)
    await ui.say(ev, ui.card('Admin log', lines or ['None']), 45)


TAGGING = set()


TAG_DEFAULT, TAG_MAX = 5, 50     # members per message: .tagall [n] text, default 5


TAG_SAFETY = 16                  # spare characters below Telegram's limit
TEXT_LIMIT, CAPTION_LIMIT = 4096, 1024
TAG_HEAD = re.compile(r'\S+(?:\s+(all|\d+)(?=\s|$))?\s*', re.I)


def _typed_after(message, cut):
    """The text after the first `cut` characters, with its formatting (bold, quotes, spoilers, links ...)."""
    text = (message.message or '')[cut:].rstrip()
    start, end = ui.units((message.message or '')[:cut]), ui.units(text)
    entities = []
    for entity in message.entities or []:
        left = max(entity.offset - start, 0)
        right = min(entity.offset + entity.length - start, end)
        if right > left:
            moved = copy.copy(entity)
            moved.offset, moved.length = left, right - left
            entities.append(moved)
    return text, entities


def _mention_groups(people, per, budget):
    """Split members into messages of up to `per` each (None: no number limit) that fit `budget` visible units."""
    groups, group, used = [], [], 0
    for u in people:
        name = ui.display_name(u)
        size = ui.units(name) + 1
        if group and (len(group) == per or used + size > budget):
            groups.append(group)
            group, used = [], 0
        group.append((u, name))
        used += size
    if group:
        groups.append(group)
    return groups


def _tag_message(text, entities, group):
    """The typed text, unchanged, followed by the mentions of one group."""
    body = text + '\n\n' if text else ''
    entities = list(entities)
    for n, (user, name) in enumerate(group):
        body += ' ' if n else ''
        entities.append(types.InputMessageEntityMentionName(
            offset=ui.units(body), length=ui.units(name), user_id=utils.get_input_user(user)))
        body += name
    return body, entities


async def tagall_cmd(ev):
    """.tagall [n | all] text  ·  .tagall stop. n members per message; all mentions everyone in one message.

    The text keeps its formatting and attached photo or file. Used as a reply, it replies to that message."""
    if not await ui.group_only(ev):
        return
    words = ui.arg_of(ev).split()
    if words and words[0].lower() == 'stop':
        TAGGING.discard(ev.chat_id)
        return await ui.say(ev, ui.card('Tagging stopped'), 3)
    message = ev.message
    if (message.message or '') != ev.raw_text:   # run by a bound sticker: the text is the bound command, not the sticker
        message = types.Message(id=0, peer_id=None, date=None, message=ev.raw_text)
    head = TAG_HEAD.match(message.message or '')
    option = (head.group(1) or '').lower()
    everyone, per = option == 'all', TAG_DEFAULT
    if option and not everyone:
        per = int(option)
        if not 1 <= per <= TAG_MAX:
            return await ui.say(ev, ui.card('Usage', [f'Choose 1 to {TAG_MAX} members per message, or use <code>.tagall all</code>']), 5)
    if ev.chat_id in TAGGING:
        return await ui.say(ev, ui.card('Already tagging'), 3)
    TAGGING.add(ev.chat_id)
    try:
        text, entities = _typed_after(message, head.end())
        media = None if isinstance(message.media, types.MessageMediaWebPage) else message.media
        if not text and not media:
            text = 'Attention'
        limit = TEXT_LIMIT
        if media:   # captions are shorter than messages, except for Premium accounts
            me = await state.client.get_me()
            limit = TEXT_LIMIT if getattr(me, 'premium', False) else CAPTION_LIMIT
        budget = limit - ui.units(text) - TAG_SAFETY
        if budget < 100:
            return await ui.say(ev, ui.card('Text too long', ['Shorten it to leave room for the mentions']), 8)
        people = [u async for u in state.client.iter_participants(ev.chat_id, limit=None if everyone else 200)
                  if not u.bot and not u.deleted]
        reply_to = ev.reply_to_msg_id
        for n, group in enumerate(_mention_groups(people, None if everyone else per, budget)):
            if n:
                await asyncio.sleep(pace())
            if ev.chat_id not in TAGGING:
                break
            body, marks = _tag_message(text, entities, group)
            if media:
                send = functools.partial(state.client.send_file, ev.chat_id, media, caption=body,
                                         formatting_entities=marks, reply_to=reply_to)
            else:
                send = functools.partial(state.client.send_message, ev.chat_id, body, formatting_entities=marks,
                                         reply_to=reply_to, link_preview=bool(message.media))
            try:
                await send()
            except FloodWaitError as e:   # Telegram asked us to slow down: wait, then send
                await asyncio.sleep(e.seconds + 1)
                await send()
            if not n:
                await ev.delete()   # only after the first send, so a failure keeps the typed text
    finally:
        TAGGING.discard(ev.chat_id)


FLWAIT_PRESETS = pacing.PRESETS


FLWAIT_MAX = 60


def parse_flwait(arg):
    """'safe' -> 3, '2.5' -> 2.5. Returns None when the text is not a preset or a number from 0 to 60."""
    arg = arg.strip().lower()
    if arg in FLWAIT_PRESETS:
        return FLWAIT_PRESETS[arg]
    try:
        value = float(arg)
    except ValueError:
        return None
    return value if 0 <= value <= FLWAIT_MAX else None


def pace():
    """Seconds between the bot's Telegram requests (set with .flwait). Tag-all also uses it between messages."""
    return pacing.gap()


def flwait_card():
    """What .flwait shows: the mode, the pauses in use, and what safe mode adds."""
    current = pacing.mode()
    label = current if current != 'custom' else f'custom ({pace():g}s)'
    lines = [f'Mode: <b>{label}</b>', f'Between sends: {pace():g}s']
    if pacing.is_safe():
        lines += [f'Between scan pages: {pacing.SCAN_PAUSE_SAFE:g}s',
                  'Flood waits: the bot tells you how long to wait']
    else:
        lines.append('Scans run at full speed · <code>.flwait safe</code> paces them')
    lines += ['Presets: fast (0.5s) · normal (1s) · safe (3s) · off', f'Or any number of seconds from 0 to {FLWAIT_MAX}']
    return ui.card('Flood wait', lines)


async def flwait_cmd(ev):
    """.flwait [fast|normal|safe|off|seconds]: set the pause between requests. No argument shows the current mode."""
    arg = ui.arg_of(ev).strip().lower()
    if arg:
        value = parse_flwait(arg)
        if value is None:
            return await ui.say(ev, ui.card('Usage', ['<code>.flwait safe</code> · <code>.flwait 4</code>',
                                                      'Presets: fast (0.5s), normal (1s), safe (3s), off',
                                                      'safe also paces scans and reports flood waits',
                                                      f'Or any number of seconds from 0 to {FLWAIT_MAX}']), 10)
        settings.CONFIG['flwait'] = value
        settings.CONFIG['flwait_mode'] = arg if arg in pacing.PRESETS else 'custom'
        settings.save_cfg(settings.CONFIG)
    await ui.say(ev, flwait_card(), 15)


async def _purge_own(ev, count):
    """Delete your newest `count` messages in this chat (None: all of them), then the command itself."""
    key = (ev.chat_id, 'purgeme')
    mass.ACTIVE.add(key)
    pause = mass.batch_plan()[1]
    stopped = False
    async with Progress(ev, 'Finding your messages') as bar:
        try:
            ids = []
            async for message in state.client.iter_messages(ev.chat_id, from_user='me', wait_time=pacing.scan_wait()):
                if key not in mass.ACTIVE or len(ids) == count:
                    break
                if message.id != ev.id:   # the command shows the progress: it goes last
                    ids.append(message.id)
            bar.total, bar.label = len(ids), 'Deleting'
            for start in range(0, len(ids), mass.DELETE_CHUNK):
                if start:
                    await asyncio.sleep(pause)
                if key not in mass.ACTIVE:
                    stopped = True
                    break
                await bar.delete(ev.chat_id, ids[start:start + mass.DELETE_CHUNK])
                if bar.blocked:
                    break
            stopped = stopped or key not in mass.ACTIVE
        except asyncio.CancelledError:
            await bar.finish('Stopped', complete=False)
            raise
        finally:
            mass.ACTIVE.discard(key)
        await _finish_delete(bar, stopped)


async def purgeme_cmd(ev):
    """.purgeme [n | all]: delete only your own messages. 'all' is for groups and asks for confirmation."""
    arg = ui.arg_of(ev).lower()
    key = (ev.chat_id, 'purgeme')
    if arg == 'stop':
        mass.ACTIVE.discard(key)
        return await ui.say(ev, ui.card('Stopping'), 4)
    if key in mass.ACTIVE:
        return await ui.say(ev, ui.card('Already running', ['Send <code>.purgeme stop</code> first']), 5)
    if arg == 'all':
        if not await ui.group_only(ev):
            return
        mass.PENDING[key] = (time.time(), None)
        return await ui.say(ev, ui.card('Confirm purgeme', [
            '🧹 All your messages in this group', '⚠️ This cannot be undone'],
            f'✅ <code>.purgeme yes</code> within {mass.CONFIRM_SECONDS}s · ignore to cancel'), mass.CONFIRM_SECONDS)
    if arg == 'yes':
        pending = mass.PENDING.pop(key, None)
        if not pending or time.time() - pending[0] > mass.CONFIRM_SECONDS:
            return await ui.say(ev, ui.card('Nothing to confirm'), 4)
        return await _purge_own(ev, None)
    if arg and not (arg.isdecimal() and int(arg) > 0):
        return await ui.say(ev, ui.card('Usage', ['<code>.purgeme 20</code> · your last 20 messages',
                                                  '<code>.purgeme all</code> · all of yours in this group']), 8)
    await _purge_own(ev, int(arg or 1))


COMMANDS = [
    Command(('pin',), pin_cmd, '.pin', 'pin the replied message', 'Messages'),
    Command(('unpin',), unpin_cmd, '.unpin', 'unpin the replied message', 'Messages'),
    Command(('del',), del_cmd, '.del', 'delete the replied message', 'Messages'),
    Command(('purge',), purge_cmd, '.purge', 'delete from replied message to newest (max 100)', 'Messages',
            guide='Reply to the first message with .purge'),
    Command(('purgeme',), purgeme_cmd, '.purgeme [n|all]', 'delete your own messages', 'Messages'),
    Command(('lock',), lock_cmd, '.lock [all|media|stickers|links|polls|invite|pin|info]',
            'lock a permission for everyone', 'Chat and admin tools',
            guide='.lock all/media/stickers/links/polls/invite/pin/info'),
    Command(('unlock',), unlock_cmd, '.unlock [same options]', 'unlock a permission', 'Chat and admin tools',
            guide='.unlock media'),
    Command(('slow',), slow_cmd, '.slow 10s|30s|1m|5m|15m|1h|off', 'slow mode for the group', 'Chat and admin tools',
            guide='.slow 30s or off'),
    Command(('tagall',), tagall_cmd, '.tagall [n|all] text  ·  .tagall stop', 'mention members, 5 each · all = everyone',
            'Chat and admin tools',
            guide='.tagall 10 message  ·  .tagall all message  ·  .tagall stop'),
    Command(('flwait',), flwait_cmd, '.flwait [fast|normal|safe|off|secs]', 'pause between all bot actions',
            'Chat and admin tools'),
    Command(('admins',), admins_cmd, '.admins', 'list the admins', 'Chat and admin tools'),
    Command(('ginfo',), ginfo_cmd, '.ginfo', 'group link, ID and membership stats', 'Chat and admin tools'),
    Command(('audit',), audit_cmd, '.audit', 'last 15 admin actions', 'Chat and admin tools'),
]
