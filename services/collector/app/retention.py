"""GDPR retention: delete rows older than SNARE_RETENTION_DAYS, in the background.

    retention = Retention(pool, days=30)
    task = asyncio.create_task(retention.run_forever())   # once now, then hourly

Same rule as laravel-snare's `snare:prune`: a row exactly `days` old is kept,
anything older is deleted. Which timestamp counts, per table:

    snare_events      created_at   when it happened (Laravel's clock; intake
                                   refuses events more than a few minutes off)
    tarpit_requests   started_at
    session_scores    visit_end    a visit goes once its last activity is old

Deletes run in chunks, so the first run on a big table does not hold one long
lock. A failing run is logged and retried at the next interval: retention must
never take intake or the tarpit down with it.

With several uvicorn workers each one runs this. Deleting is idempotent, so
that costs a few extra queries and nothing else.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta

import asyncpg

log = logging.getLogger("snare.collector")

INTERVAL_SECONDS = 3600
CHUNK = 5000

# Fixed table and column names, never from input: the only place SQL is built from strings.
TABLES: tuple[tuple[str, str], ...] = (
    ("snare_events", "created_at"),
    ("tarpit_requests", "started_at"),
    ("session_scores", "visit_end"),
)


class Retention:
    def __init__(self, pool: asyncpg.Pool, days: int, *,
                 now: Callable[[], datetime] = lambda: datetime.now(UTC),
                 sleep: Callable[[float], Awaitable[object]] = asyncio.sleep,
                 chunk: int = CHUNK) -> None:
        self._pool = pool
        self._days = days
        self._now = now
        self._sleep = sleep
        self._chunk = chunk

    async def run_once(self) -> dict[str, int]:
        """Delete old rows from every table. Returns rows deleted per table."""
        cutoff = self._now() - timedelta(days=self._days)
        deleted: dict[str, int] = {}
        for table, column in TABLES:
            # ctid is the row's physical address: a cheap way to pick "these N
            # rows" in a table without a single-column key (session_scores).
            sql = (f"DELETE FROM {table} WHERE ctid = ANY(ARRAY("
                   f"SELECT ctid FROM {table} WHERE {column} < $1 LIMIT $2))")
            total = 0
            while True:
                status = await self._pool.execute(sql, cutoff, self._chunk)
                count = int(status.split()[-1])   # asyncpg returns "DELETE <n>"
                total += count
                if count < self._chunk:
                    break
            deleted[table] = total
        if any(deleted.values()):
            # Counts only, never row contents.
            log.info("retention: deleted rows older than %d days: %s", self._days,
                     ", ".join(f"{t} {n}" for t, n in deleted.items()))
        return deleted

    async def run_forever(self, interval: float = INTERVAL_SECONDS) -> None:
        """Run now, then every `interval` seconds, until cancelled (at shutdown)."""
        while True:
            try:
                await self.run_once()
            except Exception as error:  # a background task: nobody else would see it
                log.warning("retention run failed, retrying in %ds: %s", interval, type(error).__name__)
            await self._sleep(interval)
