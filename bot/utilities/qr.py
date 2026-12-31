""".qr: a QR code image for text, or for a replied message. Each code gets a cozy colour pair."""
import asyncio
import html
import random
import shutil
import tempfile
import qrcode
from qrcode.image.pil import PilImage
from bot.core import state, ui
from bot.commands.registry import Command

MAX_CHARS = 800   # long enough for links and short notes; a QR code cannot hold more than about 2900 bytes

# (dark modules, light background). Each dark colour is much darker than its background, so phone cameras still read it.
COZY_PALETTES = (
    ('#4B2E1F', '#FFF4E0'),   # espresso on cream
    ('#5B2A4F', '#FBE3E8'),   # plum on blush
    ('#2F4F3A', '#E4F1E6'),   # forest on mint
    ('#1F3A5F', '#E3EEF8'),   # navy on sky
    ('#6B2A1E', '#F7E9D7'),   # terracotta on sand
    ('#1E5257', '#DDF2EE'),   # deep teal on seafoam
)


CAPTION_LIMIT = 900   # Telegram allows 1024 characters in a caption, counted after escaping; keep a margin
PREVIEW = 150          # characters shown when the full text does not fit


def caption_of(text):
    """The text as a collapsible, monospace blockquote. Shows all of it when it fits, otherwise a preview."""
    body = html.escape(text, False)
    if len(body) > CAPTION_LIMIT:
        body = html.escape(text[:PREVIEW], False) + '…'
    return f'<blockquote expandable><code>{body}</code></blockquote>'


def make(text, path, palette=None):
    fill, back = palette or random.choice(COZY_PALETTES)
    code = qrcode.QRCode(border=4)
    code.add_data(text)
    code.make(fit=True)
    code.make_image(image_factory=PilImage, fill_color=fill, back_color=back).save(path)
    return path


async def qr_cmd(ev):
    """.qr text, or reply with .qr to encode the replied message."""
    reply = await ev.get_reply_message()
    text = ui.arg_of(ev) or (reply.raw_text if reply and reply.raw_text else '')
    if not text:
        return await ui.say(ev, ui.card('Usage', ['<code>.qr https://example.com</code>',
                                                  'Or reply to a message with <code>.qr</code>']), 6)
    text = text[:MAX_CHARS]
    tmp = tempfile.mkdtemp()
    try:
        path = await asyncio.to_thread(make, text, tmp + '/qr.png')
        await state.client.send_file(ev.chat_id, path, caption=caption_of(text),
                                     parse_mode='html', reply_to=ev.reply_to_msg_id)
        await ev.delete()
    except Exception as e:
        await ui.say(ev, ui.card('Failed', [html.escape(str(e), False)[:200]]), 8)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


COMMANDS = [
    Command(('qr',), qr_cmd, '.qr text', 'QR code for text or a replied message', 'Utilities'),
]
