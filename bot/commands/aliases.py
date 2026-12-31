"""Sticker shortcuts: bind a sticker to any command, then send the sticker to run that command.

The bound command runs as if it had been typed, with the sticker standing in for the message.
If the sticker is sent as a reply, the command acts on the replied message (a bound .ban bans that person).
"""
import html

from bot.commands import registry
from bot.commands.registry import Command, Listener
from bot.core import settings, state, system, ui


def _is_sticker(event):
    return bool(event.sticker)


def _bindings():
    return settings.CONFIG.setdefault('sticker_cmds', {})


async def setcmd_cmd(ev):
    """.setcmd .ban  (reply to a sticker): bind that sticker to the command."""
    reply = await ev.get_reply_message()
    if not reply or not reply.sticker:
        return await ui.say(ev, ui.card('Usage', ['Reply to a sticker with <code>.setcmd .ban</code>',
                                                  'Then send that sticker to run the command']), 10)
    words = ui.arg_of(ev).strip().lstrip('.').split()
    if not words:
        return await ui.say(ev, ui.card('Usage', ['Reply to a sticker with <code>.setcmd .ban</code>']), 10)
    two_words = ' '.join(words[:2]).lower()
    name = two_words if len(words) > 1 and registry.find(two_words) else words[0].lower()
    if name == 'setcmd' or registry.find(name) is None:
        return await ui.say(ev, ui.card('Unknown command', [f'No command named <code>.{html.escape(name, False)}</code>']), 8)
    command = '.' + ' '.join(words)
    _bindings()[str(reply.document.id)] = command
    settings.save_cfg(settings.CONFIG)
    await ui.say(ev, ui.card('Sticker saved', [f'Runs <code>{html.escape(command, False)}</code>',
                                              'Send the sticker to run it, or as a reply to act on that person']), 10)


async def unsetcmd_cmd(ev):
    """.unsetcmd (reply to a sticker): remove the binding."""
    reply = await ev.get_reply_message()
    if not reply or not reply.sticker:
        return await ui.say(ev, ui.card('Usage', ['Reply to a bound sticker with <code>.unsetcmd</code>']), 8)
    if _bindings().pop(str(reply.document.id), None) is None:
        return await ui.say(ev, ui.card('Not bound', ['That sticker has no command']), 8)
    settings.save_cfg(settings.CONFIG)
    await ui.say(ev, ui.card('Sticker removed', ['The sticker no longer runs a command']), 6)


class _StickerCommand:
    """Shows a command handler a bound sticker as if the command had been typed.

    A sticker cannot be edited, so the handler's first reply is sent as a new message in its place
    and the sticker is removed. Later edits and the final delete act on that message.
    """

    def __init__(self, sticker_ev, text, match):
        self._ev = sticker_ev
        self.raw_text = text
        self.pattern_match = match
        self._sent = None

    def __getattr__(self, name):
        return getattr(self._ev, name)

    async def _first_reply(self, text, kwargs):
        self._sent = await state.client.send_message(self._ev.chat_id, text,
                                                     reply_to=self._ev.reply_to_msg_id, **kwargs)
        try:
            await self._ev.delete()
        except Exception:
            pass
        return self._sent

    async def edit(self, text=None, **kwargs):
        if self._sent is None:
            return await self._first_reply(text, kwargs)
        return await self._sent.edit(text, **kwargs)

    async def reply(self, text=None, **kwargs):
        if self._sent is None:
            return await self._first_reply(text, kwargs)
        return await state.client.send_message(self._ev.chat_id, text, reply_to=self._sent.id, **kwargs)

    async def delete(self):
        if self._sent is not None:
            try:
                await self._sent.delete()
            except Exception:
                pass
        try:
            await self._ev.delete()
        except Exception:
            pass


async def sticker_alias(ev):
    """Your own sticker with a binding: run its command through the normal handler."""
    command = settings.CONFIG.get('sticker_cmds', {}).get(str(ev.document.id))
    if not command:
        return
    handler, match = registry.find_route(command)
    if handler is None:
        return await state.client.send_message(ev.chat_id, ui.card(
            'Unknown command', [f'The bound command <code>{html.escape(command, False)}</code> no longer exists']),
            parse_mode='html', reply_to=ev.reply_to_msg_id)
    await system.safe(handler)(_StickerCommand(ev, command, match))


COMMANDS = [
    Command(('setcmd',), setcmd_cmd, '.setcmd .command', 'bind the replied sticker to a command', 'Stickers',
            guide='.setcmd .ban (reply to a sticker)'),
    Command(('unsetcmd',), unsetcmd_cmd, '.unsetcmd', 'remove the binding from a sticker', 'Stickers'),
]
LISTENERS = [Listener(sticker_alias, dict(outgoing=True, func=_is_sticker))]
