"""Gemini quota: usage counters per key and model, Pacific-time daily resets, and slot reservation."""
import os
import json
import time
from datetime import timedelta
from datetime import datetime
from datetime import timezone
import hashlib
import threading
from zoneinfo import ZoneInfo
from bot.core import settings, store


USAGE, DEAD, STATS = {}, set(), {'calls': 0, 'tokens': 0}


LOCK = threading.Lock()


USAGE_FILE = settings.DATA + '/gemini_usage.json'


class QuotaError(Exception):
    pass


def tag(text):
    return hashlib.sha256(text.encode()).hexdigest()[:10]


def pacific():
    try:
        return datetime.now(ZoneInfo('America/Los_Angeles'))
    except Exception:
        return datetime.now(timezone(timedelta(hours=-8)))


def until_reset():
    now = pacific()
    return (now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1) - now).total_seconds()


def load_usage():
    if not USAGE:
        try:
            raw = store.read(USAGE_FILE)
            if raw:
                USAGE.update(json.loads(raw))
        except (OSError, ValueError):
            pass


def save_usage():
    text = json.dumps(USAGE)
    if store.enabled():
        store.write(USAGE_FILE, text)
        return
    tmp = USAGE_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, USAGE_FILE)


def slot(project, model):
    s = USAGE.setdefault(f'{tag(project)}|{model}', {'day': '', 'rpd': 0, 'recent': [], 'cool': 0,
                                                     'strikes': 0, 'learned': {}})
    today = str(pacific().date())
    if s['day'] != today:
        s.update(day=today, rpd=0, cool=0, strikes=0, learned={})
    s['recent'] = [r for r in s['recent'] if time.time() - r[0] < 60]
    return s


def limits(s, model):
    rpm, tpm, rpd = settings.LIMITS.get(model, (5, 100000, 20))
    learned = s['learned']
    return learned.get('rpm', rpm), learned.get('tpm', tpm), learned.get('rpd', rpd)


def wait_time(s, model, tokens):
    rpm, tpm, rpd = limits(s, model)
    now = time.time()
    if s['rpd'] >= rpd:
        return until_reset()
    wait = max(0, s['cool'] - now)
    full = len(s['recent']) >= rpm or sum(r[1] for r in s['recent']) + tokens > tpm
    if full:
        wait = max(wait, 60 - (now - s['recent'][0][0]) if s['recent'] else 60)
    return wait


def reserve(keys, models, tokens):
    with LOCK:
        load_usage()
        waits = []
        for model in models:
            ready = []
            for key, project in keys:
                if tag(key) in DEAD or model in DEAD:
                    continue
                s = slot(project, model)
                wait = wait_time(s, model, tokens)
                if wait:
                    waits.append(wait)
                    continue
                rpm, _, rpd = limits(s, model)
                last = s['recent'][-1][0] if s['recent'] else 0
                ready.append(((s['rpd'] / rpd, len(s['recent']) / rpm, last), key, s))
            if ready:
                _, key, s = min(ready, key=lambda r: r[0])
                entry = [time.time(), tokens]
                s['recent'].append(entry)
                s['rpd'] += 1
                save_usage()
                return (key, model, s, entry), 0
        return None, min(waits) if waits else None


def penalise(s, model, body):
    delay, daily = 0, False
    err = body.get('error') if isinstance(body, dict) else None
    for detail in (err.get('details', []) if isinstance(err, dict) else []):
        raw_delay = detail.get('retryDelay')
        if raw_delay:
            try:
                delay = max(delay, float(str(raw_delay).rstrip('s')))
            except ValueError:
                pass
        for v in detail.get('violations', []):
            quota = v.get('quotaId', '')
            name = ('rpd' if 'PerDay' in quota else 'tpm' if 'Token' in quota else 'rpm')
            daily = daily or name == 'rpd'
            if str(v.get('quotaValue', '')).isdecimal() and int(v['quotaValue']) > 0:
                s['learned'][name] = int(v['quotaValue'])
    s['strikes'] += 1
    backoff = min(15 * 2 ** (s['strikes'] - 1), 600)
    s['cool'] = time.time() + (until_reset() if daily else max(delay, backoff))


def estimate(text):
    return len(text.encode()) // 3 + 1


def clip(text, tokens=settings.MAX_INPUT):
    return text.encode()[:max(0, tokens) * 3].decode('utf-8', 'ignore')
