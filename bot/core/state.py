"""Shared runtime state: the Telegram client, the async locks set at startup, and background tasks."""
import asyncio

client = None
SLOTS = None
BACKGROUND = set()   # strong references to fire-and-forget tasks; asyncio may drop a task that has none


def spawn(awaitable):
    """Start a background task that is kept alive until it finishes."""
    task = asyncio.ensure_future(awaitable)
    BACKGROUND.add(task)
    task.add_done_callback(BACKGROUND.discard)
    return task
