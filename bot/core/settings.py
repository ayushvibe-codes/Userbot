"""Settings: environment variables, constants, and saved configuration."""
import os
import copy
import json
import shutil
import logging
import sys
import time

from bot.core import store


# ================= GEMINI KEYS =================
# Set GEMINI_KEY_1, GEMINI_KEY_2, ... (one key per variable), or GEMINI_KEYS as 'key1,key2'.
# Keys from the SAME Google project share one quota: write them as 'p1=key1,p1=key2' in GEMINI_KEYS
GEMINI_KEYS = os.environ.get('GEMINI_KEYS', '')




# Used in this order for .ask and summaries; .search and summary notes use the last one first
# Override with GEMINI_MODELS='model-a,model-b' in the environment if these names change
MODELS = tuple(m.strip() for m in os.environ.get('GEMINI_MODELS', 'gemini-3.8-flash,gemini-3.5-flash-lite').split(',') if m.strip())


# (requests per minute, input tokens per minute, requests per day) for each project.
# These are starting guesses: copy your real numbers from the rate limit page in AI Studio
LIMITS = {'gemini-3.8-flash': (5, 250000, 20), 'gemini-3.5-flash-lite': (15, 250000, 500)}


# Token budget per request: about 6000 in total
MAX_INPUT = 4000


MAX_OUTPUT = 1800


# Theme for new quotes until one is saved with .qset (theme names are listed in .help q)
DEFAULT_THEME = 'dark'


# Most messages one .q quote can include
MAX_MSGS = 15


# How many quotes render at the same time (QUOTE_CONCURRENCY env var, 1 to 8). Others wait their turn.
QUOTE_CONCURRENCY = min(8, max(1, int(os.environ.get('QUOTE_CONCURRENCY', '2') or 2)))


# Seconds before the .ping result is deleted
PING_DELETE = 6




# Most messages .purge can delete at once
PURGE_LIMIT = 100


D = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # project root: bot/core/settings.py -> bot/core -> bot -> root


# Data kept between messages (settings, emoji cache, Gemini usage). The Docker image sets DATA_DIR=/data;
# on the free Render plan it is cleared on restart (see README).
DATA = os.environ.get('DATA_DIR') or D


# Time zone for .c today and .c growth, e.g. Asia/Kolkata (UTC when unset)
TIMEZONE = os.environ.get('TIMEZONE', 'UTC').strip() or 'UTC'

CFG = DATA + '/config.json'


ED = DATA + '/emoji'   # created by prepare_dirs() at startup


S = 2


FS = 22 * S


LH = int(FS * 1.35)


EW = int(FS * 1.2)


PAD = 10 * S


AV = 40 * S


G = 6 * S


MAXW = 300 * S


MH = 300 * S


B, I, MONO, U, STRIKE, SPOIL, LINK = 1, 2, 4, 8, 16, 32, 64


log = logging.getLogger(__name__)

# Version of the config.json layout. Files written before versioning have no version key and are version 0.
CONFIG_VERSION = 3   # 2: the 'font' key is gone (DejaVu only)

# key: (accepted types, default). A missing or null key gets the default. A value of the wrong type is
# replaced by the default in memory, and reported; the old file is kept as config.json.bak.
DEFAULT_PACK = 'MemesByUserBot'
SCHEMA = {
    'version': (int, CONFIG_VERSION),
    'id': ((int, str), None),
    'hash': (str, None),
    'keys': (dict, {}),
    'theme': (str, DEFAULT_THEME),
    'pack': (str, DEFAULT_PACK),   # .setpack changes it
    'autopack': (bool, False),     # .autopack on/off: add new stickers to the pack
    'autopack_only': (str, ''),    # 'q' or 'mmf' to add only those; '' adds both
    'sticker_cmds': (dict, {}),
    'sources': (dict, {}),         # keyless image sources saved with .addsource: {name: website}
    'saved_logs': (bool, None),    # .logs on/off; None follows the SAVED_LOGS environment variable
    'ghostmode': (bool, False),    # .ghostmode on/off: log DM edits & deletes to Saved Messages
    'flwait': ((int, float), 1),   # seconds between the bot's Telegram requests, see .flwait
    'flwait_mode': (str, 'normal'),  # fast, normal, safe, off or custom: safe also paces scans, see pacing.py
    'primary': (str, None),        # the AI key set with .setkey: tried first (its value is the key itself)
    'log_chat': (int, None),       # channel set with .addlogs for logs and ghostmode (None: Saved Messages)
    'telegraph_token': (str, None),  # account token made by the first .tgt
}


class ConfigError(Exception):
    """config.json cannot be used. The message says what to do; the file is never overwritten."""


def migrate(data):
    """Bring a loaded config up to CONFIG_VERSION. Version 0 (unversioned) has the same keys, so only the version is added."""
    version = data.get('version', 0)
    if not isinstance(version, int) or isinstance(version, bool):
        version = 0
    if version > CONFIG_VERSION:
        raise ConfigError(f'{CFG} was written by a newer version of this bot (config version {version}). '
                          f'Update the bot, or restore {CFG}.bak.')
    if version < CONFIG_VERSION:
        log.info('Migrating %s from version %s to %s', CFG, version, CONFIG_VERSION)
        data = {k: v for k, v in data.items() if not (version < 2 and k == 'font')}
        if 'autopck' in data:   # renamed in version 3
            data['autopack'] = data.pop('autopck')
        data['version'] = CONFIG_VERSION
    return data


def validate(data):
    """Fill defaults and check types. Returns (config, problems). Unknown keys are kept, never deleted."""
    cfg, problems = dict(data), []
    for key, (kind, default) in SCHEMA.items():
        if cfg.get(key) is None:
            cfg[key] = copy.deepcopy(default)
            continue
        value = cfg[key]
        ok = isinstance(value, kind) and not (isinstance(value, bool) and kind is int)
        if not ok:
            problems.append(f'{key} is {value!r}, which is not valid; using the default {default!r}')
            cfg[key] = copy.deepcopy(default)
    unknown = sorted(set(cfg) - set(SCHEMA))
    if unknown:
        log.info('config.json has keys this version does not use (kept): %s', ', '.join(unknown))
    return cfg, problems


def load_cfg():
    """Saved settings, validated. Nothing saved gives the defaults. Unreadable or corrupt data raises ConfigError."""
    try:
        raw = store.read(CFG)
    except Exception as e:
        raise ConfigError(f'Cannot read the saved settings ({type(e).__name__}: {e})') from e
    if raw is None:
        return validate({})[0]
    try:
        data = json.loads(raw)
    except ValueError as e:
        raise ConfigError(f'{CFG} is not valid JSON ({e}). Fix the file, or restore {CFG}.bak. '
                          'The bot has not changed it and will not start until it is readable.') from e
    if not isinstance(data, dict):
        raise ConfigError(f'{CFG} must contain a JSON object, not {type(data).__name__}.')
    migrated = migrate(data)
    cfg, problems = validate(migrated)
    for p in problems:
        log.warning('config.json: %s', p)
    if migrated is not data:
        save_cfg(cfg)  # writes the version key, keeps the old file as .bak
    return cfg


def load_api():
    # API_ID / API_HASH env vars (Render), else config.json, else a prompt when running in a terminal
    cfg = load_cfg()
    api_id = os.environ.get('API_ID') or cfg.get('id')
    api_hash = os.environ.get('API_HASH') or cfg.get('hash')
    if not api_id or not api_hash:
        if not sys.stdin.isatty():
            raise SystemExit('API_ID and API_HASH are not set. Add them as environment variables.')
        api_id = input('api_id: ').strip()
        api_hash = input('api_hash: ').strip()
        CONFIG.update(id=int(api_id), hash=api_hash)   # or the next save would drop them
        save_cfg({**cfg, 'id': int(api_id), 'hash': api_hash})
    return int(api_id), api_hash


def save_cfg(cfg):
    """Write the settings: to MongoDB when MONGODB_URL is set, otherwise atomically to config.json
    (the previous file is kept as config.json.bak)."""
    out = {**cfg, 'version': CONFIG_VERSION}
    text = json.dumps(out, ensure_ascii=False, indent=1)
    if store.enabled():
        store.write(CFG, text)
        return
    if os.path.exists(CFG):
        shutil.copy2(CFG, CFG + '.bak')
    tmp = CFG + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, CFG)


CONFIG = {}


START = time.time()


def prepare_dirs():
    """Create the data folders. Called once at startup, not on import."""
    os.makedirs(ED, exist_ok=True)
