"""config.json: defaults, migration, validation, backups, atomic writes, and clear errors."""
import json
import os

import pytest


def test_missing_file_gives_defaults(isolated_config):
    cfg = isolated_config.load_cfg()
    assert cfg['keys'] == {} and cfg['version'] == isolated_config.CONFIG_VERSION


def test_unversioned_file_migrates_and_keeps_unknown_keys(isolated_config):
    with open(isolated_config.CFG, 'w') as f:
        json.dump({'id': 1, 'hash': 'h', 'mystery': 7}, f)
    cfg = isolated_config.load_cfg()
    assert cfg['version'] == isolated_config.CONFIG_VERSION
    assert cfg['mystery'] == 7
    with open(isolated_config.CFG) as f:
        assert json.load(f)['version'] == isolated_config.CONFIG_VERSION
    assert os.path.exists(isolated_config.CFG + '.bak')


def test_bad_value_uses_default_and_is_reported(isolated_config, caplog):
    with open(isolated_config.CFG, 'w') as f:
        json.dump({'version': 1, 'flwait': 'fast'}, f)
    cfg = isolated_config.load_cfg()
    assert cfg['flwait'] == 1
    assert 'flwait' in caplog.text


def test_corrupt_file_is_an_error_and_is_not_overwritten(isolated_config):
    broken = '{"id": 1,'
    with open(isolated_config.CFG, 'w') as f:
        f.write(broken)
    with pytest.raises(isolated_config.ConfigError, match='restore'):
        isolated_config.load_cfg()
    with open(isolated_config.CFG) as f:
        assert f.read() == broken


def test_non_object_file_is_an_error(isolated_config):
    with open(isolated_config.CFG, 'w') as f:
        f.write('[1, 2]')
    with pytest.raises(isolated_config.ConfigError, match='JSON object'):
        isolated_config.load_cfg()


def test_newer_version_is_refused(isolated_config):
    with open(isolated_config.CFG, 'w') as f:
        json.dump({'version': 99}, f)
    with pytest.raises(isolated_config.ConfigError, match='newer version'):
        isolated_config.load_cfg()


def test_save_keeps_previous_file_as_backup(isolated_config):
    isolated_config.save_cfg({'emoji': {}})
    first = open(isolated_config.CFG).read()
    isolated_config.save_cfg({'emoji': {'⭐': [1, 'x']}})
    assert open(isolated_config.CFG + '.bak').read() == first
    assert not os.path.exists(isolated_config.CFG + '.tmp')


def test_save_writes_version_and_valid_json(isolated_config):
    isolated_config.save_cfg({'auto': True})
    data = json.load(open(isolated_config.CFG, encoding='utf-8'))
    assert data == {'auto': True, 'version': isolated_config.CONFIG_VERSION}


def test_quote_concurrency_is_clamped(monkeypatch):
    import importlib
    from bot.core import settings
    try:
        for raw, expected in (('99', 8), ('0', 1), ('3', 3)):
            monkeypatch.setenv('QUOTE_CONCURRENCY', raw)
            importlib.reload(settings)
            assert settings.QUOTE_CONCURRENCY == expected, raw
    finally:
        monkeypatch.delenv('QUOTE_CONCURRENCY', raising=False)
        importlib.reload(settings)


class _MemoryCollection:
    """Stands in for MongoDB: the same find_one and replace_one calls, kept in a dict."""

    def __init__(self):
        self.docs = {}

    def find_one(self, query):
        return self.docs.get(query['_id'])

    def replace_one(self, query, doc, upsert=False):
        self.docs[query['_id']] = doc


def test_settings_and_usage_are_kept_in_mongodb_when_set(monkeypatch, isolated_config):
    from bot.ai import quota
    from bot.core import store
    memory = _MemoryCollection()
    monkeypatch.setenv('MONGODB_URL', 'mongodb://example.invalid/db')
    monkeypatch.setattr(store, '_collection', memory)
    isolated_config.save_cfg({'theme': 'light'})
    assert isolated_config.load_cfg()['theme'] == 'light'
    assert 'config.json' in memory.docs            # saved in MongoDB, not in a file
    quota.USAGE.clear()
    quota.USAGE['x'] = {'rpd': 3}
    quota.save_usage()
    quota.USAGE.clear()
    quota.load_usage()
    assert quota.USAGE == {'x': {'rpd': 3}}
