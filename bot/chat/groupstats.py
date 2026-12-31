"""Group facts shared by .ginfo and .c ginfo: the group's link and its membership breakdown."""
from telethon import types
from telethon.tl import functions

from bot.core import pacing, state

ADMIN_TYPES = (types.ChannelParticipantAdmin, types.ChannelParticipantCreator,
               types.ChatParticipantAdmin, types.ChatParticipantCreator)


async def group_link(chat):
    """The public link, or the invite link when the owner is allowed to see it. None otherwise.
    It only reads: a new invite link is never created."""
    username = getattr(chat, 'username', None) or next(
        (u.username for u in getattr(chat, 'usernames', None) or () if u.active), None)
    if username:
        return f'https://t.me/{username}'
    try:
        if isinstance(chat, types.Channel):
            full = await state.client(functions.channels.GetFullChannelRequest(chat))
        else:
            full = await state.client(functions.messages.GetFullChatRequest(chat.id))
        return getattr(full.full_chat.exported_invite, 'link', None)
    except Exception:
        return None


async def member_stats(chat_id):
    """Counts by role. Each account lands in one group only (deleted, bot, admin, member),
    so the four add up to the number of accounts Telegram listed."""
    total = (await state.client.get_participants(chat_id, limit=0)).total
    counts = dict(admins=0, bots=0, members=0, deleted=0)
    async for user in pacing.members(state.client, chat_id):
        if user.deleted:
            key = 'deleted'
        elif user.bot:
            key = 'bots'
        elif isinstance(getattr(user, 'participant', None), ADMIN_TYPES):
            key = 'admins'
        else:
            key = 'members'
        counts[key] += 1
    listed = sum(counts.values())
    return dict(counts, total=max(total or 0, listed), listed=listed)
