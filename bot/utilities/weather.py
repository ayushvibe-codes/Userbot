"""Weather: .weather for a city."""
import html
import urllib.parse
import asyncio
from bot.core import ui
from bot.web.net import get_text
from bot.commands.registry import Command


def weather_icon(text):
    t = text.split(':', 1)[-1].lower()
    for words, icon in ((('thunder',), '⛈'), (('snow', 'sleet', 'blizzard', 'ice'), '❄'),
                        (('rain', 'drizzle', 'shower'), '🌧'), (('fog', 'mist', 'haze', 'smoke'), '🌫'),
                        (('partly',), '⛅'), (('cloud', 'overcast'), '☁'), (('sunny', 'clear'), '☀')):
        if any(w in t for w in words):
            return icon
    return '⛅'


async def weather_cmd(ev):
    city = ui.arg_of(ev)
    if not city:
        return await ui.say(ev, ui.card('Usage', ['<code>.weather Delhi</code>']), 4)
    url = f'https://wttr.in/{urllib.parse.quote(city)}?format=%l:+%C+%t,+feels+%f,+humidity+%h&m'
    try:
        text = await asyncio.to_thread(get_text, url)
    except OSError:
        return await ui.say(ev, ui.card('Failed', ['Weather service unreachable, try again later']), 8)
    await ui.say(ev, ui.card(f'{weather_icon(text)} Weather', [html.escape(text.strip())]))


COMMANDS = [
    Command(('weather',), weather_cmd, '.weather city', 'current weather', 'Utilities'),
]
