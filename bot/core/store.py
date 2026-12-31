"""Where the bot keeps its saved data.

Without MONGODB_URL, data is kept in JSON files on disk (the free Render plan loses them on restart).
With MONGODB_URL, the same files' contents are kept in MongoDB, so settings, sticker commands, saved AI
keys and usage counters survive restarts.
"""
import os

DB_NAME = os.environ.get('MONGODB_DB', 'userbot').strip() or 'userbot'
COLLECTION = 'data'
_client = None
_collection = None   # replaced in tests with an in-memory collection


def enabled():
    return bool(os.environ.get('MONGODB_URL', '').strip())


def collection():
    global _client
    if _collection is not None:
        return _collection
    if _client is None:
        import pymongo
        _client = pymongo.MongoClient(os.environ['MONGODB_URL'].strip(), serverSelectionTimeoutMS=8000)
    return _client[DB_NAME][COLLECTION]


def check():
    """Raise if MongoDB is set but cannot be reached. Called at startup, before any data is read or written."""
    collection().find_one({'_id': '__check__'})


def _key(path):
    return os.path.basename(path)


def read(path):
    """The saved text for this file name, or None when nothing has been saved yet."""
    if enabled():
        doc = collection().find_one({'_id': _key(path)})
        return None if doc is None else doc.get('text')
    try:
        with open(path, encoding='utf-8') as f:
            return f.read()
    except FileNotFoundError:
        return None


def write(path, text):
    """Save the text for this file name in MongoDB. File saves are handled by their callers, which keep backups."""
    key = _key(path)
    collection().replace_one({'_id': key}, {'_id': key, 'text': text}, upsert=True)
