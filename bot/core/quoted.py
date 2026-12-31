"""Selected-part quotes. In Telegram, selecting some words of a message and tapping "Quote" (Quote Selected Part)
sends a reply whose header carries only that text: MessageReplyHeader.quote_text, with quote_entities for its
bold, links and other formatting. The offsets of those entities count from the start of quote_text.

These helpers let a command act on the chosen words only, instead of the whole replied message.
"""
from telethon import types


class Excerpt:
    """A replied message cut down to the selected words. The sender, date and id are the real message's, but the
    media is dropped, so a quote of the selection shows the words alone."""

    media = photo = sticker = gif = video = video_note = document = voice = audio = None

    def __init__(self, msg, text, entities):
        self._msg = msg
        self.message = self.raw_text = text
        self.entities = entities

    def __getattr__(self, name):
        return getattr(self._msg, name)


def selected_part(ev):
    """(text, entities) of the words the command's message quotes, or None when it quotes nothing."""
    header = getattr(getattr(ev, 'message', None), 'reply_to', None)
    if not isinstance(header, types.MessageReplyHeader) or not header.quote:
        return None
    text = header.quote_text or ''
    if not text.strip():
        return None
    return text, list(header.quote_entities or [])


def excerpt(msg, ev):
    """msg reduced to the selected words when ev quotes a part of that very message; otherwise msg itself."""
    part = selected_part(ev)
    if part is None or msg is None:
        return msg
    header = ev.message.reply_to
    if header.reply_to_msg_id not in (None, msg.id):
        return msg
    return Excerpt(msg, *part)
