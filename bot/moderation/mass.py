"""Mass moderation: .banall, .unbanall, .zombies and .delall.

These act on a whole group, so each one:
- counts what it would do and asks first: send '<command> yes' within 30 seconds;
- works only in groups, and never touches admins, the group's owner, bots, or yourself (except .delall, which
  deletes the messages of everyone);
- runs in batches, with pauses set by the .flwait mode: fast, normal and safe each have their own batch size
  and pause between batches. Every request is also paced by .flwait, and a Telegram flood wait is waited out;
- stops with '<command> stop', and gives up if nothing succeeds at all (for example, when you are not an admin).
"""
import asyncio
import html
import time

from telethon import types
from telethon.errors import UserAdminInvalidError, UserNotParticipantError

from bot.commands.registry import Command
from bot.core import pacing, state, ui
from bot.core.progress import Progress

CONFIRM_SECONDS = 30
RESULT_SECONDS = 8                                                      # how long the result card stays
BATCHES = {'fast': (10, 2.0), 'normal': (5, 5.0), 'safe': (3, 12.0)}   # (items per batch, seconds between batches)
DELETE_CHUNK = 100                                                      # Telegram deletes at most 100 per request
GIVE_UP_AFTER = 5                                                       # failures in a row with no success
RESULTS = {'banall': ('Banall complete', 'Banned'), 'unbanall': ('Unbanall complete', 'Unbanned'),
           'zombies': ('Zombies removed', 'Removed'), 'delall': ('Delall complete', 'Deleted')}

PENDING = {}   # (chat id, action) -> (time asked, what was counted for it)
ACTIVE = set()  # (chat id, action) while a run is going; .<command> stop removes it


def batch_plan():
    """(items per batch, seconds between batches) for the current .flwait mode. Off and custom use normal."""
    return BATCHES.get(pacing.mode(), BATCHES['normal'])


async def _admins(chat_id):
    return {u.id async for u in state.client.iter_participants(chat_id, filter=types.ChannelParticipantsAdmins)}


async def _members(chat_id):
    return [u async for u in pacing.members(state.client, chat_id)]


def _summary(bar, action, protected=0):
    """The lines of a result card."""
    lines = [f'✅ {ui.kv(RESULTS[action][1], bar.done)}']
    if bar.failed:
        lines.append(f'⚠️ {ui.kv("Failed", bar.failed)}')
    if bar.skipped:
        lines.append(f'⏭ {ui.kv("Skipped", bar.skipped)}')
    if protected:
        lines.append(f'🛡 {ui.kv("Protected", protected)}')
    return lines


async def _end(bar, action, reason='', protected=0):
    """Close the bar. Only a run with no reason to stop reaches 100%."""
    lines = _summary(bar, action, protected)
    if reason:
        if bar.total is not None:
            lines.append(f'📍 {ui.kv("Reached", f"{bar.handled}/{bar.total}")}')
        lines.append(reason)
    await bar.finish('Stopped' if reason else RESULTS[action][0], lines, complete=not reason, seconds=RESULT_SECONDS)


async def _run(ev, action, targets, do_one, label, protected=0):
    """Work through targets in batches, showing progress and the final counts."""
    key = (ev.chat_id, action)
    ACTIVE.add(key)
    size, pause = batch_plan()
    reason = ''
    async with Progress(ev, label, len(targets)) as bar:
        try:
            for start in range(0, len(targets), size):
                if key not in ACTIVE:
                    reason = 'Stopped by you'
                    break
                for target in targets[start:start + size]:
                    try:
                        await bar.run(do_one, target)
                        bar.done += 1
                    except (UserAdminInvalidError, UserNotParticipantError):
                        bar.skipped += 1
                    except Exception:
                        bar.failed += 1
                        if bar.blocked:
                            break
                if bar.blocked:
                    reason = 'Telegram rate limit is too long, try later'
                elif bar.failed >= GIVE_UP_AFTER and not bar.done:
                    reason = 'Nothing succeeded: check your admin rights'
                if reason:
                    break
                if start + size < len(targets) and key in ACTIVE:
                    await asyncio.sleep(pause)
        except asyncio.CancelledError:
            await bar.finish('Stopped', _summary(bar, action), complete=False)
            raise
        finally:
            ACTIVE.discard(key)
        await _end(bar, action, reason, protected)


async def _banall_targets(chat_id):
    """(members to ban, how many were left out)."""
    me = (await state.client.get_me()).id
    admins = await _admins(chat_id)
    members = await _members(chat_id)
    people = [u for u in members if not u.bot and not u.deleted and u.id not in admins and u.id != me]
    return people, len(members) - len(people)


async def _ban(chat_id, user):
    await state.client.edit_permissions(chat_id, user, view_messages=False)


async def _unban(chat_id, user):
    await state.client.edit_permissions(chat_id, user, view_messages=True)


async def _kick(chat_id, user):
    await state.client.kick_participant(chat_id, user)


async def _banned_users(chat_id):
    return [u async for u in state.client.iter_participants(chat_id, filter=types.ChannelParticipantsKicked)]


async def _message_total(ev):
    """Messages in the chat apart from the command, or None when Telegram does not say."""
    try:
        total = (await state.client.get_messages(ev.chat_id, limit=0)).total
    except Exception:
        return None
    return total - 1 if getattr(ev, 'out', False) else total


async def _delete_all(ev):
    """Delete every message in the chat, a batch of 100 at a time, paused between batches."""
    key = (ev.chat_id, 'delall')
    ACTIVE.add(key)
    size, pause = batch_plan()
    batch, reason = [], ''
    async with Progress(ev, 'Deleting', await _message_total(ev)) as bar:
        try:
            async for message in state.client.iter_messages(ev.chat_id, wait_time=pacing.scan_wait()):
                if key not in ACTIVE:
                    reason = 'Stopped by you'
                    break
                if getattr(ev, 'out', False) and message.id == ev.id:
                    continue   # the command message shows the progress: keep it
                batch.append(message.id)
                if len(batch) >= DELETE_CHUNK:
                    await bar.delete(ev.chat_id, batch)
                    batch = []
                    if bar.blocked or (bar.failed and not bar.done):
                        break
                    await asyncio.sleep(pause)
            if batch and not reason and not bar.blocked and key in ACTIVE:
                await bar.delete(ev.chat_id, batch)
        except asyncio.CancelledError:
            await bar.finish('Stopped', _summary(bar, 'delall'), complete=False)
            raise
        finally:
            ACTIVE.discard(key)
        if bar.blocked:
            reason = 'Telegram rate limit is too long, try later'
        elif bar.failed and not bar.done:
            reason = 'Nothing succeeded: check your admin rights'
        await _end(bar, 'delall', reason)


async def _mass(ev, action, prepare, execute):
    """Shared flow: '.cmd' counts what would happen and asks, '.cmd yes' runs it, '.cmd stop' cancels.

    prepare(ev) returns (what to work on, card lines), or (None, reason) when there is nothing to do."""
    if not await ui.group_only(ev):
        return
    arg = ui.arg_of(ev).strip().lower()
    key = (ev.chat_id, action)
    if arg == 'stop':
        PENDING.pop(key, None)
        ACTIVE.discard(key)
        return await ui.say(ev, ui.card('Stopping', ['The run stops after the current batch']), 5)
    if arg not in ('', 'yes'):
        return await ui.say(ev, ui.card('Usage', [f'<code>.{action}</code> · shows the count and asks first',
                                                  f'<code>.{action} stop</code> · stops a run']), 8)
    if key in ACTIVE:
        return await ui.say(ev, ui.card('Already running', [f'Send <code>.{action} stop</code> first']), 5)
    if arg == 'yes':
        pending = PENDING.pop(key, None)
        if not pending or time.time() - pending[0] > CONFIRM_SECONDS:
            return await ui.say(ev, ui.card('Nothing to confirm', [f'Send <code>.{action}</code> first']), 5)
        return await execute(ev, pending[1])
    try:
        work, lines = await ui.with_progress(ev, 'Counting', prepare(ev))
    except Exception as e:
        return await ui.say(ev, ui.card('Failed', [html.escape(str(e)[:200], False)]), 8)
    if work is None:
        return await ui.say(ev, ui.card('Nothing to do', [lines]), 6)
    asked = time.time()
    PENDING[key] = (asked, work)
    await ui.say(ev, ui.card(f'Confirm {action}', lines,
                             f'✅ <code>.{action} yes</code> within {CONFIRM_SECONDS}s · ignore to cancel'),
                 CONFIRM_SECONDS)
    if PENDING.get(key, (None,))[0] == asked and time.time() - asked >= CONFIRM_SECONDS:
        del PENDING[key]   # expired: do not keep the member list in memory


async def _supergroup(ev):
    """Ban lists exist only in supergroups. In a small group Telegram would list every member as 'banned'."""
    if getattr(ev, 'is_channel', True):
        return True
    await ui.say(ev, ui.card('Supergroups only', ['This group has no ban list']), 6)
    return False


async def banall_cmd(ev):
    """.banall: ban every member. Admins, bots, deleted accounts and you are never banned."""
    async def prepare(ev):
        targets, protected = await _banall_targets(ev.chat_id)
        if not targets:
            return None, 'No members to ban'
        return (targets, protected), [f'👥 {ui.kv("Members to ban", len(targets))}',
                                      f'🛡 {ui.kv("Protected", protected)} (admins, bots, deleted, you)',
                                      '↩️ Lift later with <code>.unbanall</code>']

    async def execute(ev, work):
        targets, protected = work
        await _run(ev, 'banall', targets, lambda u: _ban(ev.chat_id, u), 'Banning', protected)

    if await _supergroup(ev):
        await _mass(ev, 'banall', prepare, execute)


async def unbanall_cmd(ev):
    """.unbanall: remove every user from the group's banned list."""
    async def prepare(ev):
        banned = await _banned_users(ev.chat_id)
        if not banned:
            return None, 'The banned list is empty'
        return banned, [f'🚫 {ui.kv("Banned users", len(banned))}', 'All of them are removed from the list']

    async def execute(ev, banned):
        await _run(ev, 'unbanall', banned, lambda u: _unban(ev.chat_id, u), 'Unbanning')

    if await _supergroup(ev):
        await _mass(ev, 'unbanall', prepare, execute)


async def zombies_cmd(ev):
    """.zombies: remove deleted accounts from the group."""
    async def prepare(ev):
        targets = [u for u in await _members(ev.chat_id) if u.deleted]
        if not targets:
            return None, 'No deleted accounts'
        return targets, [f'🧟 {ui.kv("Deleted accounts", len(targets))}', 'They are removed from this group']

    async def execute(ev, targets):
        await _run(ev, 'zombies', targets, lambda u: _kick(ev.chat_id, u), 'Removing')

    await _mass(ev, 'zombies', prepare, execute)


async def delall_cmd(ev):
    """.delall: delete every message in the group, for everyone. Slow, in batches of 100."""
    async def prepare(ev):
        total = await _message_total(ev)
        if total is not None and total <= 0:
            return None, 'No messages'
        return True, [f'💬 {ui.kv("Messages", "all" if total is None else total)}',
                      '⚠️ From everyone. This cannot be undone']

    async def execute(ev, _):
        await _delete_all(ev)

    await _mass(ev, 'delall', prepare, execute)


COMMANDS = [
    Command(('banall',), banall_cmd, '.banall', 'ban all members, after a yes', 'Moderation',
            guide='.banall  ·  then .banall yes', anon=False),
    Command(('unbanall',), unbanall_cmd, '.unbanall', 'unban everyone on the banned list, after a yes', 'Moderation',
            guide='.unbanall  ·  then .unbanall yes', anon=False),
    Command(('zombies',), zombies_cmd, '.zombies', 'remove deleted accounts', 'Moderation',
            guide='.zombies  ·  then .zombies yes', anon=False),
    Command(('delall',), delall_cmd, '.delall', 'delete all messages, in batches', 'Moderation',
            guide='.delall  ·  then .delall yes', anon=False),
]
