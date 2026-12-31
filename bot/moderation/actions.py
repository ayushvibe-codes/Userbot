"""User moderation: ban, unban, mute, unmute, kick, promote, and demote."""
import re
import html
from datetime import timedelta
from bot.core import state, ui
from bot.commands.registry import Command


async def moderate(ev, action, done, needs_time=False):
    if ev.is_private:
        return await ui.say(ev, ui.card('Groups only'), 4)
    found = await ui.target(ev)
    if not found:
        return
    entity, uid, name, rest = found
    if uid == (await state.client.get_me()).id:
        return await ui.say(ev, ui.card('Not on yourself'), 4)
    words = rest.split()
    until, lines = None, [f'User: {ui.mention(uid, name)}']
    if needs_time and words:
        m = re.fullmatch(r'(\d{1,3})([mhd])', words[0].lower())
        if m and int(m[1]):
            unit = {'m': 'minutes', 'h': 'hours', 'd': 'days'}[m[2]]
            until = timedelta(**{unit: int(m[1])})
            lines.append(f'Time: {words.pop(0)}')
    if words:
        lines.append('Reason: ' + html.escape(' '.join(words)))
    try:
        await action(ev.chat_id, entity, until)
    except Exception as e:
        return await ui.say(ev, ui.card('Failed', [html.escape(str(e))]), 8)
    await ui.say(ev, ui.card(done, lines))


async def ban_cmd(ev):
    await moderate(ev, lambda c, u, t: state.client.edit_permissions(c, u, view_messages=False), 'User banned')


async def unban_cmd(ev):
    await moderate(ev, lambda c, u, t: state.client.edit_permissions(c, u), 'User unbanned')


async def mute_cmd(ev):
    await moderate(ev, lambda c, u, t: state.client.edit_permissions(c, u, until_date=t, send_messages=False), 'User muted', True)


async def unmute_cmd(ev):
    await moderate(ev, lambda c, u, t: state.client.edit_permissions(c, u), 'User unmuted')


async def kick_cmd(ev):
    await moderate(ev, lambda c, u, t: state.client.kick_participant(c, u), 'User kicked')


async def promote_cmd(ev):
    await moderate(ev, lambda c, u, t: state.client.edit_admin(c, u, delete_messages=True, ban_users=True,
                   invite_users=True, pin_messages=True), '⭐ User promoted')


async def demote_cmd(ev):
    await moderate(ev, lambda c, u, t: state.client.edit_admin(c, u, is_admin=False), '⬇️ User demoted')


COMMANDS = [
    Command(('ban',), ban_cmd, '.ban [user] [reason]', 'ban a user', 'Moderation'),
    Command(('unban',), unban_cmd, '.unban [user]', 'unban a user', 'Moderation'),
    Command(('kick',), kick_cmd, '.kick [user]', 'remove from the group', 'Moderation'),
    Command(('mute', 'muth'), mute_cmd, '.mute [user] [10m|2h|1d] [reason]', 'mute for a time, or forever', 'Moderation',
            guide='.mute 10m reason'),
    Command(('unmute', 'unmuth'), unmute_cmd, '.unmute [user]', 'unmute a user', 'Moderation'),
    Command(('promote',), promote_cmd, '.promote [user]', 'make admin', 'Moderation'),
    Command(('demote',), demote_cmd, '.demote [user]', 'remove admin', 'Moderation'),
]
