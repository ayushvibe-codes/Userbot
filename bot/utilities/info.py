"""Identity and info: .id, .info and .save."""
import html
import io
import logging
import os
import tempfile
from telethon import errors, types
from bot.core import state, ui
from bot.commands.registry import Command

log = logging.getLogger(__name__)


async def id_cmd(ev):
    rows = [('Chat', ev.chat_id)]
    if ui.arg_of(ev) or ev.is_reply:
        found = await ui.target(ev)
        if not found:
            return
        _, uid, name, _ = found
        rows.append((name, uid))
    else:
        me = await state.client.get_me()
        rows.append(('You', me.id))
    body = '\n'.join(f'{k}: {v}' for k, v in rows)
    await ui.say(ev, ui.card('IDs', [], ui.code_block(body)), 30)


async def info_cmd(ev):
    found = await ui.target(ev)
    if not found:
        return
    entity, uid, name, _ = found
    user = getattr(entity, 'username', None)
    lines = [ui.kv('Name', ui.mention(uid, name)),
             ui.kv('ID', f'<code>{uid}</code>'),
             ui.kv('Handle', f'@{user}' if user else '<i>none</i>'),
             ui.kv('Type', 'Bot' if getattr(entity, 'bot', False) else 'User'),
             ui.kv('Premium', '✦ Yes' if getattr(entity, 'premium', False) else 'No')]
    await ui.say(ev, ui.card('User info', lines), 30)


def _is_forward_restricted(err):
    if isinstance(err, errors.ChatForwardsRestrictedError):
        return True
    name = type(err).__name__.upper()
    msg = str(err).upper()
    return any(k in name or k in msg for k in ('FORWARDS_RESTRICTED', 'CONTENT_PROTECTED', 'CHATFORWARDSRESTRICTED'))


def _send_kwargs(reply, text, entities):
    kwargs = {'caption': text}
    if text and entities:
        kwargs['formatting_entities'] = entities
    doc = getattr(reply, 'document', None)
    if doc:
        is_voice = bool(getattr(reply, 'voice', False))
        is_vnote = bool(getattr(reply, 'video_note', False))
        is_video = bool(getattr(reply, 'video', False))
        is_special = any(bool(getattr(reply, a, False)) for a in ('video', 'voice', 'video_note', 'gif', 'sticker', 'audio'))
        kwargs.update(
            attributes=getattr(doc, 'attributes', None),
            mime_type=getattr(doc, 'mime_type', None),
            voice_note=is_voice,
            video_note=is_vnote,
            supports_streaming=is_video,
            force_document=not is_special,
        )
    return kwargs


async def _send_downloaded(reply, path_or_buf, text, entities, tmp):
    kwargs = _send_kwargs(reply, text, entities)
    if getattr(reply, 'video', False):
        try:
            thumb = await state.client.download_media(reply, file=os.path.join(tmp, 'thumb.jpg'), thumb=-1)
            if thumb:
                kwargs['thumb'] = thumb
        except Exception:
            pass
    try:
        await state.client.send_file('me', path_or_buf, **kwargs)
    except Exception:
        # Retry with minimal options in case Telegram rejects copied attributes/entities/thumb
        log.warning('send_file with metadata failed, retrying minimal upload', exc_info=True)
        if hasattr(path_or_buf, 'seek'):
            path_or_buf.seek(0)
        await state.client.send_file('me', path_or_buf, caption=text)


async def _copy_to_saved(ev, reply):
    """Copy a message from a noforwards/protected chat into Saved Messages.
    Returns (True, '') on success or (False, reason) on failure."""
    text = reply.message or ''
    entities = reply.entities if text else None
    is_webpage = isinstance(reply.media, types.MessageMediaWebPage)

    if reply.media and not is_webpage:
        with tempfile.TemporaryDirectory() as tmp:
            target = reply
            path = None
            last_err = ''
            for attempt in range(2):
                try:
                    path = await state.client.download_media(target, file=tmp + os.sep)
                except Exception as e:
                    last_err = str(e)
                    log.warning('download_media failed (attempt %d)', attempt + 1, exc_info=True)
                    path = None
                if path:
                    break
                # Refetch once in case the reply message had a stale file reference or missing media
                if attempt == 0:
                    try:
                        fresh = await state.client.get_messages(ev.chat_id, ids=reply.id)
                        if fresh:
                            target = fresh
                            if not text:
                                text = fresh.message or ''
                                entities = fresh.entities if text else None
                    except Exception:
                        pass

            if path:
                try:
                    await _send_downloaded(target, path, text, entities, tmp)
                    return True, ''
                except Exception as e:
                    last_err = str(e)
                    log.error('Uploading saved media failed', exc_info=True)
                    return False, last_err

            # Fallback: download directly into memory (helps with some media types / TTL photos)
            try:
                raw = await state.client.download_media(target, file=bytes)
                if raw:
                    buf = io.BytesIO(raw)
                    ext = '.jpg' if getattr(target, 'photo', None) else (getattr(getattr(target, 'file', None), 'ext', None) or '')
                    buf.name = (getattr(getattr(target, 'file', None), 'name', None) or f'saved_{target.id}{ext}')
                    await _send_downloaded(target, buf, text, entities, tmp)
                    return True, ''
            except Exception as e:
                last_err = str(e)
                log.error('Memory download fallback failed', exc_info=True)

            if last_err:
                return False, last_err

    if text:
        await state.client.send_message('me', text, formatting_entities=entities, link_preview=is_webpage)
        return True, ''
    return False, 'Unsupported or expired media'


async def save_cmd(ev):
    reply = await ev.get_reply_message()
    if not reply:
        return await ui.say(ev, ui.card('Reply to a message'), 4)
    chat = await ev.get_chat()
    restricted = bool(getattr(chat, 'noforwards', False) or getattr(reply, 'noforwards', False))
    if not restricted:
        try:
            await reply.forward_to('me')
            return await ui.say(ev, ui.card('Saved to Saved Messages'), 2)
        except Exception as e:
            if not _is_forward_restricted(e):
                log.error('Forward failed in .save', exc_info=True)
                return await ui.say(ev, ui.card('Save failed', [html.escape(str(e)[:200], False)]), 6)

    ok, err = await ui.with_progress(ev, 'Saving', _copy_to_saved(ev, reply))
    if not ok:
        lines = [html.escape(err[:200], False)] if err else []
        return await ui.say(ev, ui.card('Could not save this message', lines), 6)
    await ui.say(ev, ui.card('Saved to Saved Messages'), 2)


COMMANDS = [
    Command(('id',), id_cmd, '.id [user]', "chat ID, your ID, or a user's ID", 'Utilities'),
    Command(('info',), info_cmd, '.info [user]', 'details about a user', 'Utilities'),
    Command(('save',), save_cmd, '.save', 'save the replied message to Saved Messages (copies in restricted chats)', 'Utilities'),
]
