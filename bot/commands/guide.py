"""The .help guide: one message with every command. Each command is one line, `.name` and a short description.
The descriptions are shortened as far as needed to fit the whole menu in one Telegram message. .help <command>
shows one command in full, and .help <category> shows one section."""
import html

from bot.commands import registry
from bot.commands.registry import Command
from bot.core import markup, ui

# (section title, optional note) in the order they appear in .help
SECTIONS = [
    ('Stickers', 'Quote flags: u · @name · r · b · i · l · #hex · theme'),
    ('Moderation', None),
    ('Messages', None),
    ('Chat and admin tools', None),
    ('Activity and charts', 'n = 1–10000 messages'),
    ('Utilities', None),
    ('AI and search', None),
    ('Owner and system', None),
]
HELP_ICONS = {
    'Stickers': '🏷️', 'Moderation': '🛡', 'Messages': '📌',
    'Chat and admin tools': '🏠', 'Activity and charts': '📊', 'Utilities': '🧰', 'AI and search': '🤖',
    'Owner and system': '⚙️',
}

# Crisp one-line descriptions keeping every command compact and readable without truncation
SHORT_DESC = {
    'q': 'Quote chat or @user + text',
    'qset': 'Save default quote style',
    'mmf': 'Meme text sticker',
    'kang': 'Add replied media to your pack',
    'setpack': 'Set default sticker pack',
    'autopack': 'Auto-add .q/.mmf to pack',
    'dl': 'Download from a social link',
    'summon': 'Send summon animation',
    'tts': 'Text to voice note',
    'ban': 'Ban a user',
    'unban': 'Unban a user',
    'kick': 'Kick a user',
    'mute': 'Mute a user',
    'unmute': 'Unmute a user',
    'promote': 'Promote user to admin',
    'demote': 'Demote admin rights',
    'ghostmode': 'Log DM edits/deletes',
    'addlogs': 'Set a log channel',
    'banall': 'Ban all members',
    'unbanall': 'Unban all banned users',
    'zombies': 'Clean deleted accounts',
    'delall': 'Delete all chat messages',
    'pin': 'Pin replied message',
    'unpin': 'Unpin replied message',
    'del': 'Delete replied message',
    'purge': 'Bulk delete from reply',
    'purgeme': 'Delete your own messages',
    'lock': 'Lock chat permissions',
    'unlock': 'Unlock chat permissions',
    'slow': 'Set slow mode delay',
    'tagall': 'Mention all members',
    'flwait': 'Set flood-wait pacing',
    'admins': 'List chat admins',
    'ginfo': 'Show group summary',
    'audit': 'Recent admin log',
    'active': 'Top active members list',
    'inactive': 'Silent members list',
    'c active': 'Top active chart + avatars',
    'c inactive': 'Active vs silent radar',
    'c report': 'Daily messages chart',
    'c growth': 'New member joins chart',
    'c sticker': 'Top stickers chart',
    'c emoji': 'Top emoji chart',
    'c today': 'Today 24h cycle chart',
    'c ginfo': 'Group infographic',
    'c details': 'Profile dossier + radar chart',
    'c ask': 'AI visual brief card',
    'c sum': 'AI recap + infographic chart',
    'calc': 'Evaluate math expression',
    'id': 'Show chat or user ID',
    'info': 'Show user profile info',
    'save': 'Forward to Saved Messages',
    'ping': 'Latency and speed test',
    'qr': 'Make a QR code',
    'tr': 'Translate text or reply',
    'weather': 'Current weather report',
    'ask': 'AI answer + web search',
    'sum': 'AI chat recap',
    'stt': 'Transcribe voice message',
    'ocr': 'Read text from photo',
    'key': 'Export keys or status',
    'setkey': 'Set primary AI key',
    'addkey': 'Save an AI provider key',
    'delkey': 'Delete a saved AI key',
    'gen': 'Make or edit AI image',
    'vid': 'Make AI video',
    'search': 'Fact-check and search modes',
    'img': 'Search HD images',
    'sources': 'List/pick image sources',
    'tgt': 'Upload text to Telegraph',
    'tgm': 'Upload media to Catbox',
    'setcmd': 'Bind sticker to command',
    'unsetcmd': 'Unbind sticker shortcut',
    'afk': 'Auto-reply when away',
    'stop': 'Cancel running task',
    'status': 'Bot health and uptime',
    'shutdown': 'Stop the userbot',
    'restart': 'Restart the userbot',
    'logs': 'Saved Messages logs on/off',
    'help': 'Command guide or details',
}

LIMIT = 3950                        # visible characters, under Telegram's 4096 limit
# Telegram keeps only 100 formatting entities per message and drops the rest. Every command name is mono (tap to
# copy), so the menu keeps its other styling to a minimum, and drops the bold headings if it would go over.
MAX_ENTITIES = 100
DESC_WIDTHS = (38, 28, 22, 16, 0)   # progressive fallback only if ever over LIMIT


def _line(cmd, width):
    key = cmd.names[0]
    name = f'<code>.{html.escape(key, False)}</code>'
    if not width:
        return name
    raw = SHORT_DESC.get(key) or ' '.join(cmd.desc.split())
    if len(raw) > width:
        raw = raw[:width - 1].rstrip() + '…'
    return f'{name} — {html.escape(raw, False)}'


_HELP_CACHE = {}


def _render(items, width, bold=True):
    blocks = []
    total = 0
    single = len(items) == 1
    use_expand = len(items) > 2
    for title, note in items:
        rows = [cmd for cmd in registry.ALL if cmd.section == title]
        if not rows:
            continue
        total += len(rows)
        icon = HELP_ICONS.get(title, '✦')
        label = f'{icon} {ui.small(title)}'
        head_line = f'{f"<b>{label}</b>" if bold else label} ({len(rows)})'
        body = [_line(cmd, width) for cmd in rows]
        lines = [head_line, *body]
        if note and single:
            lines.append(f'<i><tg-spoiler>{html.escape(note, False)}</tg-spoiler></i>')
        inner = '\n'.join(lines)
        # Each category is its own blockquote. Blocks are joined by a single line break, never a blank line,
        # so the menu has no empty gaps between the quotes.
        if use_expand:
            blocks.append(f'<blockquote expandable>{inner}</blockquote>')
        else:
            blocks.append(f'<blockquote>{inner}</blockquote>')
    title_text = ui.small('Command Deck') if len(items) > 1 else ui.small(items[0][0])
    head = f'<b>⚡ {title_text}</b>  ·  {total} commands'
    foot = '<tg-spoiler>.help &lt;cmd&gt; · .help &lt;category&gt;</tg-spoiler>'
    sep = '\n'
    return f'{head}{sep}{sep.join(blocks)}{sep}{foot}'


def build(sections=None):
    """The whole menu (or the given sections) as one message: one blockquote per category, no blank gaps."""
    items = sections if sections is not None else SECTIONS
    cache_key = (len(registry.ALL), tuple(t for t, _ in items))
    cached = _HELP_CACHE.get(cache_key)
    if cached:
        return cached
    text = ''
    for width in DESC_WIDTHS:
        text = _render(items, width)
        if ui.visible_length(text) <= LIMIT:
            break
    if len(markup.parse(text)[1]) > MAX_ENTITIES:
        text = _render(items, width, bold=False)
    if len(_HELP_CACHE) > 16:
        _HELP_CACHE.clear()
    _HELP_CACHE[cache_key] = text
    return text


# Shown only by .help img, so the main menu stays short.
IMG_HELP = (
    ('🖼 Basics', (
        ('.img sunset', 'Sends one picture for your words, or reply to a message to search its text'),
        ('.img Gojo (5)', 'Sends up to 10 pictures together as an album'),
        ('.img Gojo (1 hd)', 'Sends one picture in original quality'),
        ('.img Gojo hd', 'Sends the original as a file, without compression'),
    )),
    ('🎯 Refine', (
        ('.img avatar -movie', 'A minus sign hides results containing that word'),
        ('.img "this is fine" meme', 'Quotes find that exact phrase'),
        ('.img wallpaper site:reddit.com', 'Shows results from one website only'),
        ('.img logo filetype:png', 'Picks a file type such as png or webp, sent as a file'),
        ('.img sonic before:2019-12-10', 'Only results before a date, as a year or YYYY-MM-DD'),
        ('.img phones after:2024', 'Only results after a date, in the same format'),
        ('.img ps5 OR xbox setup', 'Matches either term, so keep OR in capitals'),
    )),
    ('🎞 GIFs', (
        ('.img cat gif', 'Adding gif finds animated results'),
        ('.img cat -gif', 'Also finds GIFs, without searching for the word itself'),
    )),
    ('🛡 Filters', (
        ('.img filter safe on|off', 'Keeps results safe for work when on'),
        ('.img filter noai on|off', 'Hides most AI-generated pictures when on'),
    )),
    ('🌐 Sources', (
        ('.img (yandex) sunset', 'Searches the source you name in brackets first'),
        ('.img example.com 3 cats', 'Takes pictures from that website'),
        ('.sources', 'Lists every source'),
        ('.addsource name website', 'Adds a website as a source, no key needed'),
    )),
)


def img_help():
    blocks = []
    for title, rows in IMG_HELP:
        body = '\n'.join(f'<code>{html.escape(cmd, False)}</code>\n↳ {note}' for cmd, note in rows)
        blocks.append(f'<blockquote expandable><b>{title}</b>\n{body}</blockquote>')
    return f'<b>🔍 {ui.small("Image search")}</b>\n' + '\n'.join(blocks)


def _match_category(topic):
    q = (topic or '').strip().lower()
    if not q:
        return None
    hits = [(t, note) for t, note in SECTIONS if q in t.lower()]
    return hits or None


async def show_help(ev, seconds=60):
    """Show the whole guide as one organized message, then remove it after a while."""
    await ui.say(ev, build(), seconds)


async def help_cmd(ev):
    """.help: the whole guide. .help <command|category>: one command or one category."""
    topic = ui.arg_of(ev).lstrip('.').lower().strip()
    if not topic:
        return await show_help(ev)
    cmd = registry.find(topic)
    if cmd is not None and cmd.names[0] == 'img':
        return await ui.say(ev, img_help(), 90)
    if cmd is not None:
        lines = [html.escape(cmd.desc, False)]
        if len(cmd.names) > 1:
            lines.append('Aliases: ' + ', '.join(f'<code>.{n}</code>' for n in cmd.names[1:]))
        if cmd.guide:
            lines.append(f'Example: <i>{html.escape(cmd.guide, False)}</i>')
        lines.append(f'Category: <tg-spoiler>{html.escape(cmd.section, False)}</tg-spoiler>')
        return await ui.say(ev, ui.card(f'.{cmd.names[0]}', lines, code=cmd.syntax), 35)
    matched = _match_category(topic)
    if matched:
        return await ui.say(ev, build(matched), 50)
    cats = ' · '.join(f'<code>{t.split()[0].lower()}</code>' for t, _ in SECTIONS)
    await ui.say(ev, ui.card('Unknown command', [
        f'Nothing matched <code>{html.escape(topic, False)}</code>',
        f'Categories: {cats}',
    ]), 12)


COMMANDS = [
    Command(('help',), help_cmd, '.help [command|category]', 'command guide, item, or category', 'Owner and system'),
]
