"""AI providers: Gemini REST calls, Groq and OpenRouter fallbacks, the saved AI keys, and the primary key."""
import base64
import os
import re
import json
import urllib.parse
import time
import urllib.request
from bot.web import net
from bot.core import settings, ui
from bot.ai.quota import DEAD, LOCK, QuotaError, STATS, clip, estimate, penalise, reserve, save_usage, tag


TEXT_TIMEOUT = 35   # seconds before a stuck text request moves on to the next key or model


def numbered_env(prefix):
    """Values of PREFIX_1, PREFIX_2, ... in number order. Empty values are skipped."""
    pattern = re.compile(re.escape(prefix) + r'_(\d+)')
    found = sorted((int(m[1]), v.strip()) for k, v in os.environ.items() if (m := pattern.fullmatch(k)))
    return [v for _, v in found if v]


def env_keys(name):
    """NAME (a comma list), then NAME_2, NAME_3, ... in number order: the order the variables are written in."""
    plain = [v.strip() for v in os.environ.get(name, '').split(',') if v.strip()]
    return plain + numbered_env(name)


def gemini_key_env():
    """Keys from GEMINI_KEY_1, GEMINI_KEY_2, ... (in number order), then GEMINI_KEYS as a comma list."""
    saved = list(settings.CONFIG.get('keys', {}).get('gemini', []))
    return numbered_env('GEMINI_KEY') + settings.GEMINI_KEYS.split(',') + saved


def all_keys():
    found = {}
    for item in ','.join(gemini_key_env()).split(','):
        project, _, key = item.strip().rpartition('=')
        if key and (key not in found or project):
            found[key] = project or key
    return list(found.items())


# Models whose thinkingLevel accepts MINIMAL (Gemini 3.x Flash-Lite, 3.5 and 3.6 Flash, 3 Flash preview).
# Gemini 3.7 and 3.8 Flash and the Gemini 4 models reject MINIMAL, so it is never sent to them.
MINIMAL_PREFIXES = ('gemini-3.1-flash-lite', 'gemini-3.5-', 'gemini-3.6-', 'gemini-3-flash')


def thinking_config(model, fast):
    """generationConfig.thinkingConfig for one request, or None.

    Gemini 3 and 4 take an uppercase thinkingLevel. Gemini 2.5 and earlier take thinkingBudget instead,
    so for those models nothing is sent and the model default applies."""
    if not model.startswith(('gemini-3', 'gemini-4')):
        return None
    wants_minimal = fast or 'lite' in model
    level = 'MINIMAL' if wants_minimal and model.startswith(MINIMAL_PREFIXES) else 'LOW'
    return {'thinkingLevel': level}


def media_tokens(media):
    """Rough token cost of attached media: an image is about 1000 tokens, audio about 1 token per 64 bytes."""
    return sum(1000 if mime.startswith('image/') else len(data) // 64 + 1 for mime, data in media)


def gemini_body(system, content, max_out, model, fast, media=()):
    """The JSON body for generateContent. Kept separate from the network call so tests can check it.
    media is a list of (mime type, bytes): photos or audio sent inline, before the text."""
    generation = {'maxOutputTokens': max_out or settings.MAX_OUTPUT}
    thinking = thinking_config(model, fast)
    if thinking:
        generation['thinkingConfig'] = thinking
    parts = [{'inline_data': {'mime_type': mime, 'data': base64.b64encode(data).decode()}} for mime, data in media]
    parts.append({'text': content})
    return {'system_instruction': {'parts': [{'text': system}]},
            'contents': [{'parts': parts}],
            'generationConfig': generation}


def gemini(system, content, keys, models=None, max_out=None, fast=False, media=(), patient=True):
    """patient=False: when no key has quota right now, raise at once instead of waiting for it (used for the primary key)."""
    models = models or settings.MODELS
    content = clip(content, settings.MAX_INPUT - estimate(system))
    tokens = estimate(system) + estimate(content) + media_tokens(media)
    attempts, waited, error = 0, 0, None
    while attempts < 2 * len(keys) * len(models):
        chosen, wait = reserve(keys, models, tokens)
        if not chosen:
            if wait is None:
                raise QuotaError('No working Gemini key. Check .key status')
            if not patient:
                raise QuotaError('Gemini quota is used up for this key right now')
            if waited + wait > 65:
                mins = int(wait // 60) + 1
                raise QuotaError(f'Gemini quota used up, retry in about {mins} min')
            time.sleep(wait + 0.5)
            waited += wait
            continue
        key, model, s, entry = chosen
        attempts += 1
        body = gemini_body(system, content, max_out, model, fast, media)
        req = urllib.request.Request(
            f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',
            data=json.dumps(body).encode(), headers={'Content-Type': 'application/json', 'x-goog-api-key': key})
        try:
            with urllib.request.urlopen(req, timeout=90 if media else TEXT_TIMEOUT) as r:
                data = json.load(r)
        except urllib.error.HTTPError as e:
            error = e
            try:
                detail = json.loads(e.read())
            except Exception:
                detail = {}
            if not isinstance(detail, dict):
                detail = {}
            err = detail.get('error')
            message = str(err.get('message', '')) if isinstance(err, dict) else str(err or '')
            with LOCK:
                if e.code == 429:
                    penalise(s, model, detail)
                elif e.code in (401, 403) or (e.code == 400 and 'API key' in message):
                    DEAD.add(tag(key))
                elif e.code == 404:
                    DEAD.add(model)
                elif e.code >= 500:
                    s['strikes'] += 1
                    s['cool'] = time.time() + min(10 * 2 ** (s['strikes'] - 1), 300)
                else:
                    raise ValueError(f'Gemini rejected the request: {message[:200]}') from e
                save_usage()
            continue
        except OSError as e:
            error = e
            with LOCK:
                s['cool'] = time.time() + 15
            continue
        used = data.get('usageMetadata', {})
        with LOCK:
            s['strikes'] = 0
            entry[1] = used.get('promptTokenCount', tokens)
            STATS['calls'] += 1
            STATS['tokens'] += used.get('totalTokenCount', tokens)
            save_usage()
        candidate = (data.get('candidates') or [{}])[0]
        parts = candidate.get('content', {}).get('parts', [])
        text = ''.join(p.get('text', '') for p in parts if not p.get('thought')).strip()
        if not text:
            if candidate.get('finishReason') == 'MAX_TOKENS' and attempts < 2 * len(keys) * len(models):
                error = 'empty answer (MAX_TOKENS)'
                max_out = 2 * (max_out or settings.MAX_OUTPUT)   # thinking used the whole allowance: give it room
                continue
            raise ValueError(f'Empty answer ({candidate.get("finishReason", "blocked")})')
        return text
    raise QuotaError(f'All keys failed: {error}')


def gemini_quick(system, content, model, max_out, timeout):
    """One small Gemini request for an optional step: no retries, no waiting for quota, a short timeout.
    Raises on any problem, including a cut-off answer, so the caller can carry on without it."""
    keys = primary_first(all_keys())
    primary = primary_entry()
    groups = (keys[:1], keys[1:]) if primary and primary[0] == 'gemini' else (keys,)
    tokens = estimate(system) + estimate(content)
    chosen = next((c for c in (reserve(g, [model], tokens)[0] for g in groups if g) if c), None)
    if not chosen:
        raise QuotaError('no Gemini key with quota right now')
    key, model, s, entry = chosen
    req = urllib.request.Request(
        f'https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent',
        data=json.dumps(gemini_body(system, content, max_out, model, True)).encode(),
        headers={'Content-Type': 'application/json', 'x-goog-api-key': key})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 429:
            try:
                detail = json.loads(e.read())
            except Exception:
                detail = {}
            with LOCK:
                penalise(s, model, detail)
                save_usage()
        raise
    used = data.get('usageMetadata', {})
    with LOCK:
        s['strikes'] = 0
        entry[1] = used.get('promptTokenCount', tokens)
        STATS['calls'] += 1
        STATS['tokens'] += used.get('totalTokenCount', tokens)
        save_usage()
    candidate = (data.get('candidates') or [{}])[0]
    parts = (candidate.get('content') or {}).get('parts') or []
    text = ''.join(p.get('text', '') for p in parts if not p.get('thought')).strip()
    if not text or candidate.get('finishReason', 'STOP') != 'STOP':
        raise ValueError(f'no complete answer ({candidate.get("finishReason")})')
    return text


def mask(key):
    return f'{key[:4]}…{key[-4:]}' if len(key) > 10 else '…'


def bare_key(entry):
    """The key itself from a saved entry, which may be written as 'project=key'."""
    return entry.strip().rpartition('=')[2]


def key_list():
    """Every AI key in serial order: Gemini first, then Groq, then OpenRouter. This is the numbering .key,
    .delkey and .setkey use. Each item is (serial, provider, key, saved), where saved means .delkey can remove it."""
    gem_saved = {bare_key(k) for k in settings.CONFIG.get('keys', {}).get('gemini', [])}
    items = [('gemini', key, key in gem_saved) for key, _ in all_keys()]
    for provider, key in other_keys():
        items.append((provider, key, key in set(settings.CONFIG.get('keys', {}).get(provider, []))))
    return [(n, provider, key, saved) for n, (provider, key, saved) in enumerate(items, 1)]


def primary_entry():
    """(provider, key) of the key chosen with .setkey, or None when none is set or that key is no longer set."""
    wanted = settings.CONFIG.get('primary')
    if not wanted:
        return None
    for _, provider, key, _ in key_list():
        if key == wanted:
            return provider, key
    return None


# ================= AI PROVIDERS =================
# Gemini is tried first. Groq and OpenRouter (OpenAI-compatible) are tried when Gemini fails.
# Their keys come from .addkey, or from the environment: GROQ_API_KEY, GROQ_API_KEY_2, GROQ_API_KEY_3, ...
# (and the same for OPENROUTER_API_KEY). A comma list in GROQ_API_KEY also works.
PROVIDER_URLS = {'groq': 'https://api.groq.com/openai/v1/chat/completions',
                 'openrouter': 'https://openrouter.ai/api/v1/chat/completions'}


PROVIDER_MODELS = {'groq': 'llama-3.3-70b-versatile', 'openrouter': 'openrouter/auto'}


ADDKEY_PROVIDERS = ('gemini', 'groq', 'openrouter')


# Key prefixes that tell the provider apart, so .setkey can take a full key without a provider name
KEY_PREFIXES = (('gsk_', 'groq'), ('sk-or-', 'openrouter'), ('AIza', 'gemini'))


def guess_provider(key):
    return next((provider for prefix, provider in KEY_PREFIXES if key.startswith(prefix)), None)


def other_keys():
    """(provider, key) pairs for Groq and OpenRouter: saved keys first, then environment variables in order."""
    found = []
    for provider in PROVIDER_URLS:
        saved = list(settings.CONFIG.get('keys', {}).get(provider, []))
        env = env_keys(provider.upper() + '_API_KEY')
        found += [(provider, key) for key in dict.fromkeys(saved + env)]
    return found


def ai_ready():
    return bool(all_keys() or other_keys())


def chat_completion(provider, key, system, content, max_out):
    model = os.environ.get(provider.upper() + '_MODEL', '').strip() or PROVIDER_MODELS[provider]
    body = {'model': model, 'max_tokens': max_out or settings.MAX_OUTPUT,
            'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': content}]}
    data = net.fetch_json(PROVIDER_URLS[provider], headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'},
                      body=json.dumps(body).encode(), timeout=TEXT_TIMEOUT)
    choices = data.get('choices') or [{}]
    text = ((choices[0].get('message') or {}).get('content') or '').strip()
    if not text:
        raise ValueError('empty answer')
    return text


def call_one(provider, key, system, content, models=None, max_out=None, fast=False, media=()):
    """One attempt with one key. Gemini does not wait for quota here, so a busy primary key fails at once."""
    if provider == 'gemini':
        project = dict(all_keys()).get(key, key)
        return gemini(system, content, [(key, project)], models, max_out, fast, media, patient=False)
    return chat_completion(provider, key, system, content, max_out)


def ai_text(system, content, keys, models=None, max_out=None, fast=False):
    """Same arguments as gemini(). The primary key (.setkey) goes first. If it fails, the normal rotation runs
    without it: Gemini, then Groq and OpenRouter. Raises QuotaError when all of them fail."""
    errors = []
    primary = primary_entry()
    skip = primary[1] if primary else None
    if primary:
        provider, key = primary
        try:
            return call_one(provider, key, system, content, models, max_out, fast)
        except Exception as e:
            errors.append(f'{provider} (primary): {e}')
    rest = [(k, p) for k, p in keys if k != skip]
    if rest:
        try:
            return gemini(system, content, rest, models, max_out, fast)
        except Exception as e:
            errors.append(f'Gemini: {e}')
    for provider, key in other_keys():
        if key == skip:
            continue
        try:
            return chat_completion(provider, key, system, content, max_out)
        except Exception as e:
            errors.append(f'{provider}: {e}')
    raise QuotaError('; '.join(errors) or 'No AI key set')


def gemini_media(system, content, keys, models, media):
    """Gemini only, for audio and images. The primary key goes first when it is a Gemini key, then the rest."""
    errors, skip = [], None
    primary = primary_entry()
    if primary and primary[0] == 'gemini':
        skip = primary[1]
        try:
            return call_one('gemini', skip, system, content, models, None, False, media)
        except Exception as e:
            errors.append(f'Gemini (primary): {e}')
    rest = [(k, p) for k, p in keys if k != skip]
    if not rest:
        raise QuotaError('; '.join(errors) or 'No Gemini key')
    try:
        return gemini(system, content, rest, models, None, False, media)
    except Exception as e:
        if errors:
            raise QuotaError('; '.join(errors + [f'Gemini: {e}'])) from e
        raise


def primary_first(keys):
    """Gemini keys with the primary key moved to the front, for callers that try keys in order."""
    primary = primary_entry()
    if not primary or primary[0] != 'gemini':
        return keys
    return sorted(keys, key=lambda item: item[0] != primary[1])


def save_key(provider, key):
    """Save a key in config.json (once). Returns how many keys are saved for that provider."""
    keys = settings.CONFIG.setdefault('keys', {}).setdefault(provider, [])
    if key not in keys:
        keys.append(key)
    settings.save_cfg(settings.CONFIG)
    return len(keys)


def store_key(provider, key):
    """Save a key in config.json and return the confirmation card."""
    count = save_key(provider, key)
    return ui.card('Key saved', [f'{provider}: <code>{mask(key)}</code>', f'{count} key(s) saved for {provider}'])
