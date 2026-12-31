"""`.addlogs`: choose a private channel for the bot's logs and ghostmode alerts."""
import html
import logging
import re

from telethon import types, utils
from telethon.tl import functions

from bot.commands.registry import Command
from bot.core import settings, state, ui

log = logging.getLogger(__name__)


async def _resolve(link):
    """The chat behind an invite link, a private post link (t.me/c/...), an ID or a username."""
    invite = re.search(r'(?:t\.me/(?:\+|joinchat/)|tg://join\?invite=)([\w-]+)', link)
    if invite:
        found = await state.client(functions.messages.CheckChatInviteRequest(invite.group(1)))
        if not isinstance(found, types.ChatInviteAlready):
            raise ValueError('join that channel first')
        return found.chat
    private = re.search(r't\.me/c/(\d+)', link)
    if private or re.fullmatch(r'-100\d+', link):
        peer = types.PeerChannel(int(private.group(1) if private else link[4:]))
        try:
            return await state.client.get_entity(peer)
        except ValueError:
            await state.client.get_dialogs()
            return await state.client.get_entity(peer)
    return await state.client.get_entity(link)


def _problem(chat):
    """Why this chat cannot be the log channel, or None."""
    if not getattr(chat, 'broadcast', False):
        return 'That is not a channel'
    if getattr(chat, 'username', None) or getattr(chat, 'usernames', None):
        return 'That channel is public: logs hold private DMs, so use a private one'
    rights = getattr(chat, 'admin_rights', None)
    if not (getattr(chat, 'creator', False) or getattr(rights, 'post_messages', False)):
        return 'You cannot post in that channel'
    return None


async def addlogs_cmd(ev):
    """.addlogs <link> | off: send logs and ghostmode alerts to a private channel."""
    arg = ui.arg_of(ev)
    if arg.lower() == 'off':
        settings.CONFIG['log_chat'] = None
        settings.save_cfg(settings.CONFIG)
        return await ui.say(ev, ui.card('Log channel removed', ['Logs go to Saved Messages']), 6)
    if not arg:
        where = 'your log channel' if settings.CONFIG.get('log_chat') else 'Saved Messages'
        return await ui.say(ev, ui.card('Log channel', [
            f'Logs now go to <b>{where}</b>',
            '<code>.addlogs channel-link</code>  ·  <code>.addlogs off</code>']), 10)
    try:
        chat = await _resolve(arg)
        problem = _problem(chat)
        if problem:
            return await ui.say(ev, ui.card('Not set', [problem]), 10)
        chat_id = utils.get_peer_id(chat)
        await state.client.send_message(chat_id, ui.card('Log channel set', ['Logs and ghostmode alerts arrive here']),
                                        parse_mode='html')
    except Exception as e:
        log.warning('.addlogs could not use that link', exc_info=True)
        reason = str(e) if isinstance(e, ValueError) else type(e).__name__
        return await ui.say(ev, ui.card('Not set', [html.escape(reason[:200], False)]), 10)
    settings.CONFIG['log_chat'] = chat_id
    settings.save_cfg(settings.CONFIG)
    await ui.say(ev, ui.card('Log channel set', ['Logs and ghostmode alerts go there now']), 6)


COMMANDS = [
    Command(('addlogs',), addlogs_cmd, '.addlogs link | off', 'set a log channel', 'Chat and admin tools',
            guide='.addlogs https://t.me/+invite  ·  .addlogs off', anon=False),
]
