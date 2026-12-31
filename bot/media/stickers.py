"""Sending stickers, and saving them to the user's own packs with Telegram's sticker API.

- `.setpack <link/name>` saves the pack to add to. A pack that does not exist yet is created on the first add.
- `.autopack [on|off] [.q|.mmf]` adds new stickers to that pack (off by default; both kinds unless one is named).
- `.kang [emoji]` adds the replied media to the pack. With no saved pack, it creates one.

Every addition ends with a short message linking the pack, with its link preview. .autopack additions run in
the background, so they never delay or undo the sticker that was sent. Additions run one at a time.
"""
import asyncio
import html
import logging
import re

from telethon import utils
from telethon.tl import functions, types

from bot.commands.registry import Command
from bot.core import markup, settings, state, ui
from bot.media import convert

log = logging.getLogger(__name__)

PACK_TITLE = 'My Stickers'    # title of a pack the bot creates
NOTICE_SECONDS = 15           # how long a result message stays

PACK_LINK = re.compile(r'(?:https?://)?t\.me/addstickers/([A-Za-z0-9_]+)', re.I)
PACK_NAME = re.compile(r'^[A-Za-z][A-Za-z0-9_]{2,63}$')
BOT_PACK = re.compile(r'_by_\w*bot$', re.I)   # this ending is reserved for packs made by bots

_lock = (None, None)          # (event loop, lock), made on first use


def parse_pack(text):
    """Extract a sticker pack short name from a link or bare name, or return None."""
    raw = (text or '').strip()
    m = PACK_LINK.search(raw)
    if m:
        return m.group(1)
    return raw if PACK_NAME.match(raw) else None


def pack_link(name, title=None):
    return f'<a href="https://t.me/addstickers/{html.escape(name)}">{html.escape(title or name, False)}</a>'


async def send(chat_id, sticker, emoji, reply_to=None):
    """Post a sticker (never a file or a video) and keep it out of the recent stickers."""
    if sticker.video:
        shape = types.DocumentAttributeVideo(duration=3, w=sticker.width, h=sticker.height)
    else:
        shape = types.DocumentAttributeImageSize(sticker.width, sticker.height)
    message = await state.client.send_file(
        chat_id, sticker.file(), reply_to=reply_to, mime_type=sticker.mime, force_document=False,
        nosound_video=True if sticker.video else None,   # otherwise a silent video can become a GIF
        attributes=[shape, types.DocumentAttributeSticker(alt=emoji, stickerset=types.InputStickerSetEmpty())])
    try:
        await state.client(functions.messages.SaveRecentStickerRequest(
            id=utils.get_input_document(message.document), unsave=True))
    except Exception:
        pass
    return message


# ---------------------------------------------------------------- packs (Telegram's own sticker API)

def _pack_lock():
    """One addition at a time, so two first additions cannot create two packs."""
    global _lock
    loop = asyncio.get_running_loop()
    if _lock[0] is not loop:
        _lock = (loop, asyncio.Lock())
    return _lock[1]


def _rpc_error(error, code):
    """True for the Telegram error `code`, whether or not Telethon has a class of its own for it."""
    class_name = ''.join(word.capitalize() for word in code.split('_')) + 'Error'
    return getattr(error, 'message', None) == code or type(error).__name__ == class_name


async def _pack_item(sticker, emoji):
    """Upload the sticker's file, without posting it anywhere, and describe it as a pack entry."""
    if sticker.video:
        shape = types.DocumentAttributeVideo(duration=3, w=sticker.width, h=sticker.height)
    else:
        shape = types.DocumentAttributeImageSize(sticker.width, sticker.height)
    handle = sticker.file()
    media = types.InputMediaUploadedDocument(
        file=await state.client.upload_file(handle), mime_type=sticker.mime,
        nosound_video=True if sticker.video else None,
        attributes=[shape, types.DocumentAttributeFilename(handle.name),
                    types.DocumentAttributeSticker(alt=emoji, stickerset=types.InputStickerSetEmpty())])
    uploaded = await state.client(functions.messages.UploadMediaRequest(peer=types.InputPeerSelf(), media=media))
    return types.InputStickerSetItem(document=utils.get_input_document(uploaded.document), emoji=emoji)


async def _create_pack(item, name):
    try:
        await state.client(functions.stickers.CreateStickerSetRequest(
            user_id=types.InputUserSelf(), title=PACK_TITLE, short_name=name, stickers=[item]))
    except Exception as e:
        if _rpc_error(e, 'PACK_SHORT_NAME_OCCUPIED'):
            raise ValueError(f'The pack {name} belongs to someone else. Choose your own with .setpack') from e
        if _rpc_error(e, 'PACK_SHORT_NAME_INVALID'):
            raise ValueError(f'Telegram does not accept the pack name {name}. Choose another with .setpack') from e
        raise
    try:   # show it in the sticker panel
        await state.client(functions.messages.InstallStickerSetRequest(
            stickerset=types.InputStickerSetShortName(short_name=name), archived=False))
    except Exception:
        log.warning('Pack %s was created but not installed', name, exc_info=True)


def saved_pack():
    """The pack chosen with .setpack, or the built-in one."""
    return settings.CONFIG.get('pack') or settings.DEFAULT_PACK


async def add_to_pack(sticker, emoji, pack=None):
    """Add a sticker to `pack` (default: the saved one), creating the pack if needed. Returns (name, title)."""
    async with _pack_lock():
        name = pack or saved_pack()
        item = await _pack_item(sticker, emoji)
        try:
            result = await state.client(functions.stickers.AddStickerToSetRequest(
                stickerset=types.InputStickerSetShortName(short_name=name), sticker=item))
            return name, getattr(getattr(result, 'set', None), 'title', None) or name
        except Exception as e:
            if _rpc_error(e, 'STICKERS_TOO_MUCH'):
                raise ValueError(f'The pack {name} is full. Choose a new name with .setpack') from e
            if not _rpc_error(e, 'STICKERSET_INVALID'):
                raise
            if BOT_PACK.search(name):
                raise ValueError(f'You cannot add to {name}, which a bot made. '
                                 'Choose your own pack with .setpack') from e
        await _create_pack(item, name)
        return name, PACK_TITLE


def added_card(name, title):
    return ui.card('Sticker added', [f'Added to {pack_link(name, title)}'])


def failed_card(error):
    return ui.card('Sticker failed', [html.escape(str(error)[:250], False)])


async def notify(chat_id, text):
    """A short-lived message of its own, for work that has no command message left to edit."""
    plain, entities = markup.parse(text)
    try:
        message = await state.client.send_message(chat_id, plain, formatting_entities=entities, link_preview=True)
        await asyncio.sleep(NOTICE_SECONDS)
        await message.delete()
    except Exception:
        log.warning('Sticker notice could not be shown or removed', exc_info=True)


def autopack(chat_id, sticker, emoji, kind):
    """Called after .q and .mmf send a sticker: add it to the saved pack in the background when .autopack covers it."""
    if not settings.CONFIG.get('autopack') or settings.CONFIG.get('autopack_only') not in (None, '', kind):
        return
    pack = saved_pack()

    async def run():
        try:
            text = added_card(*await add_to_pack(sticker, emoji, pack))
        except Exception as e:
            log.error('Sticker was not added to the pack', exc_info=True,
                      extra={'task': '.autopack', 'title': 'Sticker pack error'})
            text = failed_card(e)
        await notify(chat_id, text)
    state.spawn(run())


# ---------------------------------------------------------------- commands

async def setpack_cmd(ev):
    """.setpack <link/name>: save the pack used by .kang and .autopack."""
    arg = ui.arg_of(ev)
    if not arg:
        return await ui.say(ev, ui.card('Saved pack', [
            pack_link(saved_pack()), 'Change with <code>.setpack PackName</code>']), NOTICE_SECONDS, preview=True)
    short = parse_pack(arg)
    if not short:
        return await ui.say(ev, ui.card('Invalid pack', ['Provide a valid sticker pack link or short name']), 8)
    settings.CONFIG['pack'] = short
    settings.save_cfg(settings.CONFIG)
    lines = [pack_link(short)]
    if BOT_PACK.search(short):
        lines.append('A bot made this pack, so you may not be able to add to it')
    await ui.say(ev, ui.card('Pack saved', lines), NOTICE_SECONDS, preview=True)


async def autopack_cmd(ev):
    """.autopack [on|off] [.q|.mmf]: add new stickers to the saved pack. Both kinds unless one is named."""
    words = ui.arg_of(ev).lower().split()
    kinds = {w.lstrip('.') for w in words} & {'q', 'mmf'}
    if any(w.lstrip('.') not in ('on', 'off', 'q', 'mmf', 'both') for w in words) or {'on', 'off'} <= set(words):
        return await ui.say(ev, ui.card('Usage', ['<code>.autopack on|off</code>',
                                                  '<code>.autopack .q</code> · <code>.autopack .mmf</code>']), 8)
    if words:
        only = kinds.pop() if len(kinds) == 1 else ''
        if 'off' in words and only:   # turning one kind off leaves the other on, if it was on
            other = 'mmf' if only == 'q' else 'q'
            on = bool(settings.CONFIG.get('autopack')) and settings.CONFIG.get('autopack_only') != only
            settings.CONFIG.update(autopack=on, autopack_only=other if on else '')
        else:
            settings.CONFIG.update(autopack='off' not in words, autopack_only=only)
        settings.save_cfg(settings.CONFIG)
    on = bool(settings.CONFIG.get('autopack'))
    lines = [f'Auto pack: <b>{"on" if on else "off"}</b>']
    if on:
        only = settings.CONFIG.get('autopack_only')
        lines += [f'Stickers: {"." + only if only else ".q and .mmf"}', f'Pack: {pack_link(saved_pack())}']
    await ui.say(ev, ui.card('Auto pack', lines), 6, preview=True)


async def kang_cmd(ev):
    """.kang [emoji]: add the replied sticker, photo, GIF, or video to the saved pack."""
    reply = await ev.get_reply_message()
    if convert.classify(reply) is None:
        return await ui.say(ev, ui.card('Usage', [
            'Reply to a photo, sticker, GIF, or video with <code>.kang [emoji]</code>']), 10)
    typed = ui.arg_of(ev)
    if any(c.isascii() and c.isalpha() for c in typed):
        return await ui.say(ev, ui.card('Usage', ['<code>.kang 😂</code> · the word after .kang must be an emoji']), 8)
    emoji = typed or (getattr(reply.file, 'emoji', None) if reply.sticker else None) or '🔥'

    async def work():
        async with state.SLOTS:
            sticker = await convert.from_message(reply)
        return await add_to_pack(sticker, emoji)

    try:
        added = await ui.with_progress(ev, 'Adding sticker', work())
    except Exception as e:
        log.error('.kang failed', exc_info=True, extra={'task': '.kang'})
        return await ui.say(ev, failed_card(e), NOTICE_SECONDS)
    await ui.say(ev, added_card(*added), NOTICE_SECONDS, preview=True)


COMMANDS = [
    Command(('setpack',), setpack_cmd, '.setpack <link/name>', 'save the pack that stickers are added to', 'Stickers',
            guide='.setpack https://t.me/addstickers/MyPack'),
    Command(('autopack',), autopack_cmd, '.autopack [on|off] [.q|.mmf]', 'add new .q and .mmf stickers to your pack', 'Stickers',
            guide='.autopack on  ·  .autopack .mmf'),
    Command(('kang',), kang_cmd, '.kang [emoji]', 'add replied media to your pack', 'Stickers',
            guide='reply to a photo, GIF, video, or sticker with .kang 🔥'),
]
