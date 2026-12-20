"""Recompute and store the scores of one session key, one row per visit.

    store = ScoreStore(pool, weights, gap)
    scored = await store.recompute(session_key)   # [(Visit, Score), ...]

Reads the session's events (plus canary reflections naming it as origin) and
its tarpit rows, splits them into visits, scores each visit and replaces all
session_scores rows of that session key, in one transaction.

Two recomputes of the same session key take turns (advisory lock): otherwise
one that read the rows a moment earlier could finish last and overwrite a
newer score with a stale one. Each reads only after the previous one has
committed, so the last one always sees every row stored before it started.
"""

from __future__ import annotations

from datetime import timedelta

import asyncpg

from app.scoring.rules import EventFact, Score, TarpitFact, Weights, score
from app.scoring.visits import Visit, split_visits

# First half of a two-number advisory lock key; the second is hashtext(session_key).
# Postgres keeps two-number keys apart from the one-number schema lock in store_pg.
# Two session keys with the same hash only take turns; nothing goes wrong.
LOCK_SPACE = 0x73636F72  # "scor"

_EVENTS = (
    "SELECT type, decoy, session_key, origin_session_key, canary, created_at FROM snare_events "
    "WHERE session_key = $1 OR origin_session_key = $1"
)
_TARPIT = "SELECT path, status, started_at, duration_ms FROM tarpit_requests WHERE session_key = $1"
_INSERT = (
    "INSERT INTO session_scores (session_key, visit_start, visit_end, score, reasons, bait_kinds, events, "
    "pace, pace_median_s, first_bait, time_to_first_bait_s, tarpit_requests, tarpit_ms) "
    "VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)"
)


class ScoreStore:
    def __init__(self, pool: asyncpg.Pool, weights: Weights = Weights(), gap: timedelta = timedelta(minutes=30)) -> None:
        self._pool = pool
        self._weights = weights
        self._gap = gap

    async def recompute(self, session_key: str) -> list[tuple[Visit, Score]]:
        async with self._pool.acquire() as conn, conn.transaction():
            await conn.execute("SELECT pg_advisory_xact_lock($1, hashtext($2))", LOCK_SPACE, session_key)
            events = [EventFact(type=r["type"], decoy=r["decoy"], session_key=r["session_key"],
                                origin_session_key=r["origin_session_key"], at=r["created_at"], canary=r["canary"])
                      for r in await conn.fetch(_EVENTS, session_key)]
            tarpit = [TarpitFact(path=r["path"], status=r["status"], started_at=r["started_at"],
                                 duration_ms=r["duration_ms"])
                      for r in await conn.fetch(_TARPIT, session_key)]

            scored = [(v, score(session_key, v.events, v.tarpit, self._weights))
                      for v in split_visits(session_key, events, tarpit, self._gap)]

            await conn.execute("DELETE FROM session_scores WHERE session_key = $1", session_key)
            if scored:
                await conn.executemany(_INSERT, [_row(session_key, v, s) for v, s in scored])
        return scored


def _row(session_key: str, visit: Visit, s: Score) -> tuple:
    return (session_key, visit.start, visit.end, s.score, list(s.reasons), sorted(s.bait_kinds), len(visit.events),
            s.pace, s.pace_median_s, s.first_bait, s.time_to_first_bait_s, s.tarpit_requests, s.tarpit_ms)
