"""AFK auto-replies."""
import re
import html
import time
from bot.core import settings, state, ui
from bot.commands.registry import Command, Listener


AFK = {}
AUTO_REPLY = re.compile(r'Away · \d+ min')   # text of the auto-reply card, see afk_reply


async def afk_cmd(ev):
    """.afk [reason] turns AFK on. .afk off turns it off."""
    if ui.arg_of(ev).lower() in ('off', 'stop'):
        was_on = bool(AFK)
        AFK.clear()
        return await ui.say(ev, ui.card('AFK off', [] if was_on else ['Was not AFK']), 6)
    AFK.clear()
    AFK.update(on=True, reason=ui.arg_of(ev) or 'busy', typed=ui.arg_of(ev), since=time.time(), seen={})
    await ui.say(ev, ui.card('AFK on', [ui.kv('Reason', html.escape(AFK['reason'], False))]))


async def afk_reply(ev):
    if not AFK.get('on') or not (ev.is_private or ev.mentioned):
        return
    sender = await ev.get_sender()
    if getattr(sender, 'bot', False) or ev.chat_id == 777000:
        return
    if not AFK.get('on'):
        return   # turned off while the sender was being looked up
    now = time.time()
    if now - AFK['seen'].get(ev.chat_id, 0) < 600:
        return
    AFK['seen'][ev.chat_id] = now
    mins = int(now - AFK['since']) // 60
    text = ui.card(f'Away · {mins} min', [html.escape(AFK['reason'], False)])
    await ev.reply(text, parse_mode='html')


def away_time(seconds):
    d, rest = divmod(int(seconds), 86400)
    h, rest = divmod(rest, 3600)
    m, sec = divmod(rest, 60)
    parts = [f'{v}{u}' for v, u in ((d, 'd'), (h, 'h'), (m, 'm'), (sec, 's')) if v]
    return ' '.join(parts) or '0s'


async def afk_off(ev):
    # The auto-reply is sent from this account, so it comes back here as an outgoing message.
    # It starts with the card's icon, so the match is not anchored to the start of the text.
    if not AFK.get('on') or (ev.raw_text or '').startswith(('.afk', '/ig ', '/yt ', '/fb ', '/x ', '/tt ', '/snap ', '/song ')) or AUTO_REPLY.search(ev.raw_text or ''):
        return
    if ev.chat_id == settings.CONFIG.get('log_chat') or ev.chat_id == (await state.client.get_me()).id:
        return   # the log channel or Saved Messages: the bot's own logs and Ghostmode alerts arrive there while you are away
    if not AFK.get('on'):
        return   # another message (such as the next photo of an album) already ended AFK
    gone, chats = away_time(time.time() - AFK['since']), len(AFK['seen'])
    reason = AFK.get('typed', '')
    AFK.clear()
    if reason and ' ' not in reason and reason.lower().endswith('ing'):
        lines = [f'Was {html.escape(reason, False)} for {gone}']
    else:
        lines = [f'Was AFK for {gone}']
        if reason:
            lines.append('Reason: ' + html.escape(reason, False))
    if chats:
        lines.append(f'Auto-replied in {chats} chat(s)')
    text = ui.card('Back', lines)
    await state.client.send_message(ev.chat_id, text, parse_mode='html')


COMMANDS = [
    Command(('afk',), afk_cmd, '.afk [reason]', 'auto-reply in DMs and mentions', 'Chat and admin tools'),
]
LISTENERS = [Listener(afk_reply, dict(incoming=True)), Listener(afk_off, dict(outgoing=True))]
