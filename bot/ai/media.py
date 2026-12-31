""".stt and .ocr."""
import asyncio
import html

from bot.ai import providers
from bot.ai.formatting import send_long
from bot.ai.providers import gemini_media
from bot.core import settings, state, ui

# ================= MEDIA: .stt and .ocr (Gemini only, it reads audio and images) =================
MEDIA_LIMIT = 15 * 2 ** 20   # one request carries media inline; Gemini takes up to 20 MB per request


AUDIO_MIME = {'audio/ogg': 'audio/ogg', 'audio/mpeg': 'audio/mp3', 'audio/mp3': 'audio/mp3', 'audio/wav': 'audio/wav',
              'audio/x-wav': 'audio/wav', 'audio/aac': 'audio/aac', 'audio/flac': 'audio/flac', 'audio/x-flac': 'audio/flac',
              'audio/aiff': 'audio/aiff', 'audio/x-aiff': 'audio/aiff'}


IMAGE_MIME = {'image/jpeg', 'image/png', 'image/webp', 'image/heic', 'image/heif'}


async def media_reply(ev, kind):
    """(mime type, bytes) of the audio or image in the replied message, or (None, reason)."""
    rep = await ev.get_reply_message()
    if rep is None or not rep.media:
        return None, 'Reply to a voice message, audio file or image'
    if kind == 'audio':
        if rep.voice:
            mime = 'audio/ogg'
        elif rep.audio or (rep.document and (rep.document.mime_type or '').lower().startswith('audio/')):
            mime = (rep.document.mime_type if rep.document else 'audio/mpeg') or 'audio/mpeg'
        else:
            return None, 'That message has no audio'
        mime = AUDIO_MIME.get(mime.split(';', 1)[0].strip().lower())
        if not mime:
            return None, 'That audio format is not supported by Gemini'
    else:
        doc_mime = (rep.document.mime_type or '').split(';', 1)[0].strip().lower() if rep.document else ''
        if rep.photo:
            mime = 'image/jpeg'
        elif rep.document and doc_mime in IMAGE_MIME:
            mime = doc_mime
        else:
            return None, 'That message has no image Gemini can read (photo, PNG, JPEG or WebP)'
    if (getattr(rep.file, 'size', 0) or 0) > MEDIA_LIMIT:
        return None, 'That file is over 15 MB'
    data = await state.client.download_media(rep, bytes)
    if not data:
        return None, 'Could not download that file'
    return (mime, data), None


async def run_media(ev, kind, system, content, empty, head):
    """Ask Gemini about the replied media and send the answer as a quote."""
    if not providers.all_keys():
        return await ui.say(ev, ui.card('No Gemini key', ['Add one with <code>.addkey gemini YOUR_KEY</code>']), 10)
    rep = await ev.get_reply_message()
    if rep is None or not rep.media:   # nothing to work on: no bar, just the hint
        return await ui.say(ev, ui.card('Usage', ['Reply to a voice message, audio file or image']), 6)
    await ui.with_progress(ev, 'Thinking', _ask_about_media(ev, kind, system, content, empty, head))


async def _ask_about_media(ev, kind, system, content, empty, head):
    """Download, ask and answer, all behind one progress bar."""
    media, why = await media_reply(ev, kind)
    if media is None:
        return await ui.say(ev, ui.card('Usage', [why]), 6)
    try:
        answer = await ui.with_progress(ev, 'Thinking', asyncio.to_thread(
            gemini_media, system, content, providers.all_keys(), settings.MODELS[::-1], [media]))
    except Exception as e:
        return await ui.say(ev, ui.card(f'{head} failed', [html.escape(str(e))]), 10)
    await send_long(ev, ui.card(head), answer.strip() or empty, quote=True)


async def stt_cmd(ev):
    await run_media(
        ev, 'audio',
        'Transcribe the speech in this audio word for word, in the language that is spoken. Output only the '
        'transcript: no commentary, no labels, no timestamps. If there is no speech, output exactly: (no speech)',
        'Transcribe this audio.', '(no speech)', 'Transcript')


async def ocr_cmd(ev):
    await run_media(
        ev, 'image',
        'Read all the text visible in this image, exactly as written, in its original language, keeping line breaks. '
        'Output only the text: no commentary. If there is no text, output exactly: (no text)',
        'Read the text in this image.', '(no text)', 'Text in image')
