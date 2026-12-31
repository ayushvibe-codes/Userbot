""".key, .key status, .setkey, .addkey and .delkey."""
import html
import time

from bot.ai import imagegen
from bot.ai.providers import (
    ADDKEY_PROVIDERS,
    all_keys,
    bare_key,
    guess_provider,
    key_list,
    mask,
    primary_entry,
    save_key,
    store_key,
)
from bot.ai.quota import DEAD, LOCK, STATS, limits, load_usage, slot, tag
from bot.core import settings, state, ui


def key_status_lines():
    """The .key status card as plain lines. They are shown in one code block, so the columns line up."""
    items = key_list()
    primary = primary_entry()
    serial_of = {key: n for n, _, key, _ in items}
    names = {'gemini': 'Gemini', 'groq': 'Groq', 'openrouter': 'OpenRouter'}
    lines = ['Key status', '']
    if primary:
        lines.append(f'Primary key  #{serial_of[primary[1]]} {names[primary[0]]}, tried first')
    else:
        lines.append('Primary key  none (set one with .setkey)')
    lines += ['', 'AI keys']
    if not items:
        lines.append('  none set, add one with .addkey gemini KEY')
    for n, provider, key, saved in items:
        marks = ['rejected' if tag(key) in DEAD else 'ok']
        if primary and key == primary[1]:
            marks.append('primary')
        if not saved:
            marks.append('env')
        lines.append(f'{n:>2}  {names.get(provider, provider):<11} {mask(key):<10} {" · ".join(marks)}')
    if all_keys():
        lines += ['', 'Gemini quota']
        with LOCK:
            load_usage()
            for key, project in all_keys():
                lines.append(f'#{serial_of[key]} {mask(key)}' + (' · rejected' if tag(key) in DEAD else ''))
                for model in settings.MODELS:
                    s = slot(project, model)
                    rpm, tpm, rpd = limits(s, model)
                    wait = max(0, s['cool'] - time.time())
                    status = ('model unavailable' if model in DEAD else
                              f'cooling {int(wait // 60)}m {int(wait % 60)}s' if wait else 'ok')
                    lines.append(f'   {model.replace("gemini-", "")}: {status}')
                    lines.append(f'      day {s["rpd"]}/{rpd} · min {len(s["recent"])}/{rpm} · '
                                 f'tokens {sum(r[1] for r in s["recent"])}/{tpm}')
        if STATS['calls']:
            lines.append(f'Average tokens per request: {STATS["tokens"] // STATS["calls"]}')
    lines += ['', *imagegen.status_lines()]
    return lines


async def key_status_cmd(ev):
    """.key status: AI keys, the primary key, Gemini quota, and image sources."""
    await ui.say(ev, '<pre>' + html.escape('\n'.join(key_status_lines()), False) + '</pre>', 45)


async def key_cmd(ev):
    """.key sends every full key to Saved Messages (AI keys). .key status shows the status card."""
    if ui.arg_of(ev).lower() in ('stats', 'status'):
        return await key_status_cmd(ev)
    items = key_list()
    if not items:
        return await ui.say(ev, ui.card('No AI key', ['Add one with <code>.addkey gemini YOUR_KEY</code>']), 5)
    primary = primary_entry()
    ai_lines = [f'{n}. {provider} <code>{html.escape(key)}</code>' + ('' if saved else ' (from environment)')
                + (' · primary' if primary and key == primary[1] else '')
                for n, provider, key, saved in items] or ['none set']
    message = ui.card('AI keys', ai_lines)
    await state.client.send_message('me', message, parse_mode='html')
    await ui.say(ev, ui.card('Keys sent', ['Full keys are in Saved Messages', 'Delete a saved key with <code>.delkey 2</code>',
                                          'Set the key tried first with <code>.setkey 2</code>']), 6)


async def delkey_cmd(ev):
    arg = ui.arg_of(ev)
    if not arg.isdecimal():
        return await ui.say(ev, ui.card('Usage', ['<code>.delkey 2</code>', 'Serial numbers are listed by <code>.key</code>']), 8)
    serial = int(arg)
    match = next((item for item in key_list() if item[0] == serial), None)
    if not match:
        return await ui.say(ev, ui.card('Key not found', [f'No key with serial number {serial}', 'See the list with <code>.key status</code>']), 8)
    _, provider, key, saved = match
    if not saved:
        return await ui.say(ev, ui.card('Not deletable', [f'Key {serial} comes from the Render environment.',
                                                   'Remove it in Render, then redeploy']), 10)
    stored = settings.CONFIG['keys'][provider]
    stored[:] = [entry for entry in stored if bare_key(entry) != key]
    lines = [f'Deleted key {serial}: {provider} <code>{mask(key)}</code>']
    still_set = any(k == key for _, _, k, _ in key_list())
    if still_set:
        lines.append('The same key is still set in the environment, so it is still in use')
    elif settings.CONFIG.get('primary') == key:
        settings.CONFIG.pop('primary', None)
        lines.append('It was the primary key, so the primary is cleared')
    settings.save_cfg(settings.CONFIG)
    lines.append('Serial numbers have changed. Send .key status to see the new list')
    await ui.say(ev, ui.card('Key deleted', lines), 12)


async def setkey_cmd(ev):
    """.setkey serial | provider | key | off: choose the AI key that is tried first."""
    arg = ui.arg_of(ev).strip()
    if not arg:
        return await ui.say(ev, ui.card('Usage', ['<code>.setkey 2</code> · a serial number from <code>.key status</code>',
                                                  '<code>.setkey groq</code> · the first Groq key',
                                                  '<code>.setkey gsk_your_key</code> · a full key',
                                                  '<code>.setkey off</code> · back to normal rotation']), 15)
    if arg.lower() in ('off', 'none', 'clear'):
        settings.CONFIG.pop('primary', None)
        settings.save_cfg(settings.CONFIG)
        return await ui.say(ev, ui.card('Primary key cleared', ['Normal key rotation is used again']), 6)
    items = key_list()
    typed_key = False
    if arg.isdecimal():
        match = next((item for item in items if item[0] == int(arg)), None)
        if not match:
            return await ui.say(ev, ui.card('Key not found', [f'No key with serial number {arg}',
                                                              'See the list with <code>.key status</code>']), 8)
    elif arg.lower() in ADDKEY_PROVIDERS:
        name = arg.lower()
        match = next((item for item in items if item[1] == name), None)
        if not match:
            return await ui.say(ev, ui.card('No key for provider', [f'No {name} key is set',
                                                                    f'Add one with <code>.addkey {name} YOUR_KEY</code>']), 8)
    else:
        # A full key. The message is deleted first: a key must not stay in the chat.
        typed_key = True
        await ev.delete()
        known = next((item for item in items if item[2] == bare_key(arg)), None)
        provider = known[1] if known else guess_provider(bare_key(arg))
        if provider is None:
            return await state.client.send_message('me', ui.card('Unknown key', [
                'Name the provider first: <code>.addkey groq YOUR_KEY</code>',
                'or send a serial number from <code>.key status</code>']), parse_mode='html')
        if not known:
            save_key(provider, arg)
        match = next(item for item in key_list() if item[2] == bare_key(arg))
    serial, provider, key, _ = match
    settings.CONFIG['primary'] = key
    settings.save_cfg(settings.CONFIG)
    card = ui.card('Primary key set', [f'{provider} <code>{mask(key)}</code> · serial {serial}',
                                       'Tried first from now on', 'If it fails, the normal rotation takes over'])
    if typed_key:
        await state.client.send_message('me', card, parse_mode='html')
    else:
        await ui.say(ev, card, 10)


async def addkey_cmd(ev):
    words = ui.arg_of(ev).split()
    if len(words) < 2:
        return await ui.say(ev, ui.card('Usage', ['<code>.addkey groq gsk_your_key</code>', 'Providers: ' + ', '.join(ADDKEY_PROVIDERS)]), 10)
    await ev.delete()  # the key must not stay in the chat
    provider, key = words[0].lower(), words[1]
    if provider not in ADDKEY_PROVIDERS:
        return await state.client.send_message('me', ui.card('Unknown provider', [f'Use one of: {", ".join(ADDKEY_PROVIDERS)}']), parse_mode='html')
    await state.client.send_message('me', store_key(provider, key), parse_mode='html')
