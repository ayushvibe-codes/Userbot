""".summon: puts a profile photo on the template."""
import os
import html
import shutil
import asyncio
import tempfile
from bot.media.summon_gif import summon_video
from bot.core import settings, state, ui
from bot.commands.registry import Command


SUMMON_TEMPLATE = os.path.join(settings.D, 'assets', 'summon.gif')


async def summon_cmd(ev):
    """.summon [user] (or reply): puts the user's profile photo on the template's head and sends it as a video."""
    found = await ui.target(ev)
    if not found:
        return
    entity, uid, name, _ = found
    await ui.with_progress(ev, 'Summoning', _send_summon(ev, entity, uid, name))


async def _send_summon(ev, entity, uid, name):
    tmp = tempfile.mkdtemp()
    try:
        # download_big: the full-size photo, not the small thumbnail, so the face stays sharp
        photo = await state.client.download_profile_photo(entity, file=bytes, download_big=True)
        path = tmp + '/summon.mp4'
        if photo:
            await asyncio.to_thread(summon_video, photo, path, SUMMON_TEMPLATE)
        else:
            path = SUMMON_TEMPLATE   # no profile photo: send the plain template
        caption = f'<b>Summoning Jutsu 🔥 ⚡</b> {ui.mention(uid, name)}'
        await ev.delete()   # the progress bar goes before the result
        await state.client.send_file(ev.chat_id, path, caption=caption, parse_mode='html',
                               reply_to=ev.reply_to_msg_id, supports_streaming=True)
    except Exception as e:
        await ui.say(ev, ui.card('Failed', [html.escape(str(e))]), 8)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


COMMANDS = [
    Command(('summon',), summon_cmd, '.summon [user]', "put a user's photo on the cat", 'Utilities'),
]
