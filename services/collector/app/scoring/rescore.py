"""Recompute the scores of every session key, e.g. after a weight change or for data
stored before scoring existed:

    python -m app.scoring.rescore

Reads the same environment as the collector (SNARE_SECRET, DATABASE_URL,
SNARE_SCORE_*, SNARE_VISIT_GAP_MINUTES). Safe while the collector runs: each
session key goes through ScoreStore.recompute, which takes the same per-session
lock as the live recomputes. Session keys that only have old score rows left
are included, so their stale rows are removed.

Prints counts only: no session keys, no IPs.
Exit codes: 0 done, 1 database error, 2 configuration error.
"""

from __future__ import annotations

import asyncio
import sys
from datetime import timedelta

import asyncpg

from app.scoring.store import ScoreStore
from app.settings import ConfigError, Settings
from app.store_pg import apply_schema

_SESSION_KEYS = (
    "SELECT session_key FROM snare_events WHERE session_key IS NOT NULL "
    "UNION SELECT session_key FROM tarpit_requests "
    "UNION SELECT session_key FROM session_scores "
    "ORDER BY 1"
)


async def rescore_all(pool: asyncpg.Pool, store: ScoreStore) -> tuple[int, int]:
    """(session keys recomputed, visits stored)."""
    keys = [r["session_key"] for r in await pool.fetch(_SESSION_KEYS)]
    visits = 0
    for key in keys:     # one after another: a rescore must not crowd out the live intake
        visits += len(await store.recompute(key))
    return len(keys), visits


async def _run(settings: Settings) -> tuple[int, int]:
    pool = await asyncpg.create_pool(settings.database_url, min_size=1, max_size=2)
    try:
        async with pool.acquire() as conn:
            await apply_schema(conn)      # an older database may not have session_scores yet
        store = ScoreStore(pool, settings.score_weights, timedelta(minutes=settings.visit_gap_minutes))
        return await rescore_all(pool, store)
    finally:
        await pool.close()


def main(environ: dict[str, str] | None = None) -> int:
    try:
        settings = Settings.from_env(environ)
        if settings.database_url is None:
            raise ConfigError("DATABASE_URL must be set.")
    except ConfigError as error:
        print(f"rescore: {error}", file=sys.stderr)
        return 2
    try:
        sessions, visits = asyncio.run(_run(settings))
    except (OSError, asyncpg.PostgresError, asyncpg.InterfaceError) as error:
        # Type only: the message could contain the connection string.
        print(f"rescore: database error ({type(error).__name__})", file=sys.stderr)
        return 1
    print(f"rescored {sessions} session keys, {visits} visits stored")
    return 0


if __name__ == "__main__":
    sys.exit(main())
