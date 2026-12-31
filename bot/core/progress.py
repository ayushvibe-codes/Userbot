"""Live progress for mass actions: the same bar as ui.with_progress, filled from the real counts. It is drawn at once,
then every 5 seconds. A run that succeeds jumps to 100% and the bar is deleted."""
import asyncio

from telethon.errors import FloodWaitError

from bot.core import state, ui

EVERY = 5.0         # seconds between progress edits
FLOOD_TRIES = 3     # flood waits sat out for one request
FLOOD_MAX = 900     # a longer wait than this ends the run


class Progress:
    """Use as `async with`: the bar redraws on a timer, so long pauses between batches do not freeze it."""

    def __init__(self, ev, label, total=None):
        self.ev, self.label, self.total = ev, label, total
        self.done = self.failed = self.skipped = 0
        self.blocked = False    # Telegram asked for a very long wait
        self.note = ''          # shown instead of the label, for example during a flood wait
        self.bar = ui.Bar.of(ev)
        self._closed = asyncio.Event()
        self._timer = None

    async def __aenter__(self):
        self.bar.start(self.label)
        await self.draw()
        self._timer = asyncio.ensure_future(self._tick())
        return self

    async def __aexit__(self, *_):
        await self.close()
        self.bar.running = False

    async def _tick(self):
        while True:
            try:
                await asyncio.wait_for(self._closed.wait(), EVERY)
                return
            except asyncio.TimeoutError:
                await self.draw()

    async def close(self):
        """Stop the timer and wait for an edit already on its way."""
        self._closed.set()
        if self._timer:
            done, _ = await asyncio.wait({self._timer}, timeout=ui.EDIT_TIMEOUT)
            if not done:     # an edit stuck in a Telegram wait must not delay the result
                self._timer.cancel()
                await asyncio.wait({self._timer})

    @property
    def handled(self):
        return self.done + self.failed + self.skipped

    async def draw(self):
        pct = int(100 * self.handled / self.total) if self.total else 0
        await self.bar.draw(max(ui.PROGRESS_FIRST_MOVE, min(99, pct)), self.note or self.label,
                            '⏳' if self.note else '')

    async def run(self, action, *args):
        """One request, sitting out Telegram's flood waits."""
        for attempt in range(FLOOD_TRIES + 1):
            try:
                return await action(*args)
            except FloodWaitError as e:
                if attempt == FLOOD_TRIES or e.seconds > FLOOD_MAX:
                    self.blocked = True
                    raise
                self.note = f'Waiting {e.seconds}s (rate limit)'
                await self.draw()
                await asyncio.sleep(e.seconds + 1)
                self.note = ''

    async def delete(self, chat_id, ids):
        """Delete one batch and count what Telegram really removed."""
        try:
            result = await self.run(state.client.delete_messages, chat_id, ids)
        except Exception:
            self.failed += len(ids)
            return
        removed = len(ids)
        if isinstance(result, list) and result and all(hasattr(r, 'pts_count') for r in result):
            removed = min(len(ids), sum(r.pts_count for r in result))
        self.done += removed
        self.skipped += len(ids) - removed

    async def finish(self, title, lines=(), complete=True, seconds=0):
        """End the run. A complete run shows 100% and the bar is deleted. With seconds, a result card then stays
        that long. Nothing is left behind."""
        await self.close()
        if complete:
            await self.bar.complete()
        else:
            self.bar.fail()
        if seconds:
            await self.ev.edit(ui.card(title, lines), parse_mode='html', link_preview=False)
            await asyncio.sleep(seconds)
        await self.ev.delete()
