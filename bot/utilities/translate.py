"""Translation: .tr, by language name or code."""
import html
import json
import logging
import urllib.parse
import asyncio
import urllib.request
from bot.core import ui
from bot.commands.registry import Command


LANGUAGES = {'english': 'en', 'hindi': 'hi', 'urdu': 'ur', 'bengali': 'bn', 'tamil': 'ta', 'telugu': 'te',
             'marathi': 'mr', 'gujarati': 'gu', 'punjabi': 'pa', 'kannada': 'kn', 'malayalam': 'ml',
             'spanish': 'es', 'french': 'fr', 'german': 'de', 'italian': 'it', 'portuguese': 'pt', 'russian': 'ru',
             'arabic': 'ar', 'turkish': 'tr', 'japanese': 'ja', 'korean': 'ko', 'chinese': 'zh-CN', 'thai': 'th',
             'vietnamese': 'vi', 'indonesian': 'id', 'persian': 'fa', 'dutch': 'nl', 'greek': 'el', 'swahili': 'sw'}


CODES = {code.lower(): code for code in LANGUAGES.values()} | {'en': 'en'}


log = logging.getLogger(__name__)
BROWSER = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'}


def _google(text, lang):
    """Google's free web endpoint. It refuses requests that do not look like a browser's, so send a browser agent."""
    query = urllib.parse.urlencode({'client': 'gtx', 'sl': 'auto', 'tl': lang, 'dt': 't', 'q': text})
    req = urllib.request.Request('https://translate.googleapis.com/translate_a/single?' + query, headers=BROWSER)
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.loads(r.read())
    return ''.join(part[0] for part in data[0] if part and part[0])


def _mymemory(text, lang):
    """MyMemory: a second free service with no key, used when Google does not answer."""
    query = urllib.parse.urlencode({'q': text, 'langpair': f'Autodetect|{lang}'})
    req = urllib.request.Request('https://api.mymemory.translated.net/get?' + query, headers=BROWSER)
    with urllib.request.urlopen(req, timeout=15) as r:
        data = json.loads(r.read())
    out = (data.get('responseData') or {}).get('translatedText', '')
    if not out or data.get('responseStatus') not in (200, '200'):
        raise OSError(f"MyMemory gave no translation: {data.get('responseDetails', '')}")
    return out


def _ai(text, lang):
    """The bot's own AI key (Gemini, Groq or OpenRouter), used when the free services are unreachable."""
    from bot.core import settings
    from bot.ai import providers
    if not providers.ai_ready():
        raise OSError('no AI key is saved (.addkey)')
    system = 'You are a translator. Reply with the translation only, no notes, no quotes.'
    return providers.ai_text(system, f'Translate to the language with code {lang}:\n{text}',
                             providers.all_keys(), settings.MODELS, 600, True).strip()


def translate_text(text, lang):
    """Translate text to the language code lang. Tries Google, then MyMemory, then the bot's AI key.
    Raises OSError with the reason from the last service if all of them fail."""
    text = text[:2000]
    errors = []
    for service in (_google, _mymemory, _ai):
        try:
            result = service(text, lang)
            if result:
                return result
            errors.append(OSError(f'{service.__name__} returned an empty result'))
        except Exception as e:
            log.warning('%s translation failed: %s: %s', service.__name__, type(e).__name__, e)
            errors.append(e)
    reason = '; '.join(f'{type(e).__name__}: {e}' for e in errors)
    raise OSError(reason[:400])


def parse_tr(args, reply_text=''):
    """'hindi good morning' -> ('hi', 'good morning'). A language name or code first sets the target language;
    anything else is translated to English. With no text typed, the replied message is used."""
    words = args.split(maxsplit=1)
    head = words[0].lower() if words else ''
    rest = words[1] if len(words) > 1 else ''
    if head in LANGUAGES or head in CODES:
        return (LANGUAGES.get(head) or CODES[head], rest or reply_text)
    return ('en', args or reply_text)


async def tr_cmd(ev):
    """.tr [language] text, or reply with .tr [language]."""
    reply = await ev.get_reply_message()
    lang, text = parse_tr(ui.arg_of(ev), (reply.raw_text or '') if reply else '')
    if not text:
        return await ui.say(ev, ui.card('Usage', ['<code>.tr hindi good morning</code>',
                                                  'Or reply to a message with <code>.tr hindi</code>']), 6)
    try:
        translated = await ui.with_progress(ev, 'Translating', asyncio.to_thread(translate_text, text, lang))
    except Exception as e:
        log.warning('Translation failed on every service', exc_info=True)
        reason = html.escape(str(e) or 'unknown', False)[:300]
        return await ui.say(ev, ui.card('Failed', ['Translation service unreachable, try again later',
                                                  f'<code>{reason}</code>']), 12)
    names = {code: name for name, code in LANGUAGES.items()}
    target = names.get(lang, lang).capitalize()
    note = f'<i><tg-spoiler>Translated to {html.escape(target, False)}</tg-spoiler></i>'
    await ui.say(ev, ui.card('Translation', code=translated, note=note))


COMMANDS = [
    Command(('tr',), tr_cmd, '.tr [language] text', 'translate; reply with .tr hindi', 'Utilities',
            guide='.tr hi good morning'),
]
