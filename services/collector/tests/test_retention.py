"""GDPR retention: the setting, the background loop, and deletes against real Postgres.

The unit tests use a fake pool; the Postgres tests need TEST_DATABASE_URL
(and TEST_REDIS_URL for the app wiring) from compose.test.yml, skipped without.
"""

from __future__ import annotations

import asyncio
import logging
import os
import uuid
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest
from redis.asyncio import Redis

from app.main import create_app
from app.retention import TABLES, Retention
from app.settings import ConfigError, Settings
from app.store_pg import apply_schema

SECRET = "retention-test-secret-0123456789"
NOW = datetime(2026, 12, 21, 12, 0, 0, tzinfo=UTC)


# --- setting ------------------------------------------------------------------------------

def test_default_is_30_days():
    assert Settings.from_env({"SNARE_SECRET": SECRET}).retention_days == 30


@pytest.mark.parametrize("value, expected", [("1", 1), ("7", 7), ("3650", 3650)])
def test_retention_days_is_read(value, expected):
    assert Settings.from_env({"SNARE_SECRET": SECRET, "SNARE_RETENTION_DAYS": value}).retention_days == expected


@pytest.mark.parametrize("value", ["0", "-1", "3651", "30.5", "", "forever"])
def test_invalid_retention_refuses_to_start(value):
    with pytest.raises(ConfigError, match="SNARE_RETENTION_DAYS"):
        Settings.from_env({"SNARE_SECRET": SECRET, "SNARE_RETENTION_DAYS": value})


# --- loop (fake pool) ---------------------------------------------------------------------

class FakePool:
    """Answers each DELETE with the next count from `counts` (or raises)."""

    def __init__(self, counts: list[int | Exception]) -> None:
        self.counts = list(counts)
        self.calls: list[tuple[str, tuple]] = []

    async def execute(self, sql: str, *args):
        self.calls.append((sql, args))
        n = self.counts.pop(0) if self.counts else 0
        if isinstance(n, Exception):
            raise n
        return f"DELETE {n}"


@pytest.mark.asyncio
async def test_chunks_repeat_until_a_short_one_and_cutoff_is_days_back():
    # snare_events: 10 + 10 + 3; tarpit_requests: 0; session_scores: 10 + 0
    pool = FakePool([10, 10, 3, 0, 10, 0])
    deleted = await Retention(pool, 30, now=lambda: NOW, chunk=10).run_once()

    assert deleted == {"snare_events": 23, "tarpit_requests": 0, "session_scores": 10}
    assert len(pool.calls) == 6
    assert {args for _, args in pool.calls} == {(NOW - timedelta(days=30), 10)}
    assert [sql.split()[2] for sql, _ in pool.calls] == [
        "snare_events", "snare_events", "snare_events", "tarpit_requests", "session_scores", "session_scores"]


@pytest.mark.asyncio
async def test_a_failing_run_is_logged_and_the_loop_goes_on(caplog):
    pool = FakePool([RuntimeError("db down"), 0, 0, 0])
    sleeps: list[float] = []

    async def sleep(seconds: float) -> None:
        sleeps.append(seconds)
        if len(sleeps) == 2:
            raise asyncio.CancelledError   # shutdown after the second run

    with caplog.at_level(logging.WARNING, logger="snare.collector"):
        with pytest.raises(asyncio.CancelledError):
            await Retention(pool, 30, now=lambda: NOW, sleep=sleep).run_forever(interval=3600)

    assert sleeps == [3600, 3600]
    assert len(pool.calls) == 4           # 1 failed + 3 tables in the second run
    assert "retention run failed, retrying in 3600s: RuntimeError" in caplog.text
    assert "db down" not in caplog.text   # type only, never details


@pytest.mark.asyncio
async def test_nothing_deleted_logs_nothing(caplog):
    with caplog.at_level(logging.INFO, logger="snare.collector"):
        await Retention(FakePool([]), 30, now=lambda: NOW).run_once()
    assert "retention" not in caplog.text


# --- real Postgres ------------------------------------------------------------------------

DSN = os.environ.get("TEST_DATABASE_URL")
REDIS = os.environ.get("TEST_REDIS_URL")
needs_pg = pytest.mark.skipif(not DSN, reason="TEST_DATABASE_URL not set")
needs_both = pytest.mark.skipif(not (DSN and REDIS), reason="TEST_DATABASE_URL / TEST_REDIS_URL not set")


async def fresh_schema() -> asyncpg.Connection:
    conn = await asyncpg.connect(DSN)
    await conn.execute("DROP TABLE IF EXISTS snare_events, tarpit_requests, session_scores CASCADE")
    await apply_schema(conn)
    return conn


async def add_rows(conn: asyncpg.Connection, at: datetime, tag: str) -> None:
    """One row per table, all at time `at`; `tag` goes into path / session key."""
    key = tag.ljust(32, "0")[:32]
    await conn.execute(
        "INSERT INTO snare_events (event_id, v, type, method, path, status, ip, session_key, created_at) "
        "VALUES ($1, 1, 'decoy_hit', 'GET', $2, 200, '203.0.113.7', $3, $4)", uuid.uuid4(), "/" + tag, key, at)
    await conn.execute(
        "INSERT INTO tarpit_requests (session_key, area, method, path, status, bytes_sent, dripped, finished, "
        "started_at, duration_ms) VALUES ($1, '/backup/', 'GET', $2, 200, 1, true, true, $3, 10)", key, "/" + tag, at)
    await conn.execute(
        "INSERT INTO session_scores (session_key, visit_start, visit_end, score, reasons, bait_kinds, events, "
        "tarpit_requests, tarpit_ms) VALUES ($1, $2, $3, 10, '{}', '{}', 1, 1, 10)", key, at - timedelta(hours=1), at)


async def remaining(conn: asyncpg.Connection) -> dict[str, list[str]]:
    return {
        "snare_events": [r["path"] for r in await conn.fetch("SELECT path FROM snare_events ORDER BY created_at")],
        "tarpit_requests": [r["path"] for r in await conn.fetch("SELECT path FROM tarpit_requests ORDER BY started_at")],
        "session_scores": [r["session_key"].rstrip("0") for r in
                           await conn.fetch("SELECT session_key FROM session_scores ORDER BY visit_end")],
    }


@needs_pg
@pytest.mark.asyncio
async def test_old_rows_go_in_every_table_boundary_and_new_rows_stay():
    conn = await fresh_schema()
    try:
        await add_rows(conn, NOW - timedelta(days=30, seconds=1), "old")
        await add_rows(conn, NOW - timedelta(days=30), "edge")   # exactly 30 days: kept
        await add_rows(conn, NOW - timedelta(hours=1), "new")
        pool = await asyncpg.create_pool(DSN, min_size=1, max_size=2)
        try:
            deleted = await Retention(pool, 30, now=lambda: NOW).run_once()
        finally:
            await pool.close()

        assert deleted == {table: 1 for table, _ in TABLES}
        left = await remaining(conn)
        assert left == {"snare_events": ["/edge", "/new"], "tarpit_requests": ["/edge", "/new"],
                        "session_scores": ["edge", "new"]}
        # The dashboard views still work and show what is left.
        assert await conn.fetchval("SELECT count(*) FROM dash_events") == 2
        assert await conn.fetchval("SELECT count(*) FROM dash_tarpit") == 2
        assert await conn.fetchval("SELECT count(*) FROM dash_visits") == 2
    finally:
        await conn.close()


@needs_pg
@pytest.mark.asyncio
async def test_many_rows_are_deleted_in_chunks():
    conn = await fresh_schema()
    try:
        for i in range(25):
            await add_rows(conn, NOW - timedelta(days=40, minutes=i), f"o{i}")
        await add_rows(conn, NOW, "new")
        pool = await asyncpg.create_pool(DSN, min_size=1, max_size=2)
        try:
            deleted = await Retention(pool, 30, now=lambda: NOW, chunk=10).run_once()
        finally:
            await pool.close()

        assert deleted == {table: 25 for table, _ in TABLES}
        assert await remaining(conn) == {"snare_events": ["/new"], "tarpit_requests": ["/new"],
                                         "session_scores": ["new"]}
    finally:
        await conn.close()


@needs_both
@pytest.mark.asyncio
async def test_the_app_runs_retention_at_startup_with_its_own_clock():
    conn = await fresh_schema()
    redis = Redis.from_url(REDIS)
    await redis.flushdb()
    await redis.aclose()
    try:
        await add_rows(conn, NOW - timedelta(days=8), "old")
        await add_rows(conn, NOW - timedelta(days=6), "new")
        app = create_app(Settings(secret=SECRET, database_url=DSN, redis_url=REDIS, retention_days=7),
                         clock=lambda: NOW.timestamp())
        async with app.router.lifespan_context(app):
            for _ in range(100):   # the task runs beside startup; give it up to ~5 s
                if await conn.fetchval("SELECT count(*) FROM session_scores") == 1:   # the last table
                    break
                await asyncio.sleep(0.05)
        assert await remaining(conn) == {"snare_events": ["/new"], "tarpit_requests": ["/new"],
                                         "session_scores": ["new"]}
    finally:
        await conn.close()
