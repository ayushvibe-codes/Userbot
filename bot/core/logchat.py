"""Where logs and ghostmode alerts go: the channel set with .addlogs, otherwise Saved Messages."""
import logging
import sys

from bot.core import settings, state

log = logging.getLogger(__name__)


async def send(method, *args, **kwargs):
    """Call client.send_message or client.send_file (`method`) for the log channel.
    Falls back to Saved Messages, so nothing is lost when the channel cannot be reached."""
    chat = settings.CONFIG.get('log_chat')
    if chat:
        try:
            try:
                return await getattr(state.client, method)(chat, *args, **kwargs)
            except ValueError:   # after a restart a TG_SESSION login has not seen the channel yet
                await state.client.get_dialogs()
                return await getattr(state.client, method)(chat, *args, **kwargs)
        except Exception as e:
            # stderr, not logging: an error logged here would be sent through here again
            sys.stderr.write(f'Log channel send failed ({type(e).__name__}); using Saved Messages\n')
    return await getattr(state.client, method)('me', *args, **kwargs)
