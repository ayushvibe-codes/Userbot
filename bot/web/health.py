"""Rests a search engine that keeps failing, and says so in the log: a scraper has probably broken."""
import logging
import threading
import time

log = logging.getLogger(__name__)
LIMIT, REST_SECONDS = 3, 300
_fails, _until, _lock = {}, {}, threading.Lock()


def usable(engines):
    """The (name, function) engines that are not resting. All of them if every one is resting."""
    now = time.monotonic()
    with _lock:
        ready = tuple(e for e in engines if _until.get(e[0], 0) <= now)
    return ready or tuple(engines)


def report(name, ok):
    with _lock:
        if ok:
            _fails.pop(name, None)
            _until.pop(name, None)
            return
        _fails[name] = _fails.get(name, 0) + 1
        if _fails[name] >= LIMIT:
            _until[name] = time.monotonic() + REST_SECONDS
            log.warning('%s failed %d times in a row, resting it for %d seconds', name, _fails[name], REST_SECONDS)
