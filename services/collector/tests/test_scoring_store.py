"""Storing visit scores in Postgres (real database from compose.test.yml).

Needs TEST_DATABASE_URL; skipped without.
"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest
import pytest_asyncio

from app.scoring.rules import Weights
from app.scoring.store import LOCK_SPACE, ScoreStore
from app.store_pg import apply_schema

DSN = os.environ.get("TEST_DATABASE_URL")
pytestmark = [pytest.mark.skipif(not DSN, reason="TEST_DATABASE_URL not set"), pytest.mark.asyncio]

ME = "a" * 32
OTHER = "b" * 32
T0 = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)


@pytest_asyncio.fixture
async def pool():
    conn = await asyncpg.connect(DSN)
    await conn.execute("DROP TABLE IF EXISTS snare_events, tarpit_requests, session_scores CASCADE")
    await apply_schema(conn)
    await conn.close()
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=10)
    yield pool
    await pool.close()


async def add_event(db, type_: str, seconds: float, session: str = ME, decoy: str | None = None,
                    canary: str | None = None, origin: str | None = None) -> None:
    await db.execute(
        "INSERT INTO snare_events (event_id, v, type, decoy, method, path, status, session_key, canary, "
        "origin_session_key, created_at) VALUES ($1, 1, $2, $3, 'GET', '/x', 200, $4, $5, $6, $7)",
        uuid.uuid4(), type_, decoy, session, canary, origin, T0 + timedelta(seconds=seconds))


async def add_tarpit(db, path: str, seconds: float, ms: int = 20_000, session: str = ME, status: int = 200) -> None:
    await db.execute(
        "INSERT INTO tarpit_requests (session_key, area, method, path, status, bytes_sent, dripped, finished, "
        "started_at, duration_ms) VALUES ($1, '/backup/', 'GET', $2, $3, 100, true, true, $4, $5)",
        session, path, status, T0 + timedelta(seconds=seconds), ms)


async def rows(db, session: str = ME) -> list[asyncpg.Record]:
    return await db.fetch("SELECT * FROM session_scores WHERE session_key = $1 ORDER BY visit_start", session)


async def test_schema_can_be_applied_twice(pool):
    async with pool.acquire() as conn:
        await apply_schema(conn)
        assert await conn.fetchval("SELECT count(*) FROM session_scores") == 0


async def test_a_session_without_activity_stores_nothing(pool):
    assert await ScoreStore(pool).recompute(ME) == []
    assert await rows(pool) == []


async def test_one_visit_is_stored_with_every_column(pool):
    await add_event(pool, "robots_fetch", 0)
    await add_event(pool, "decoy_hit", 6, decoy="env_file")
    await add_event(pool, "honeytoken_used", 12)
    await add_tarpit(pool, "/backup/", 18, ms=30_000)
    await add_tarpit(pool, "/backup/users-2026-07-26.sql", 50, ms=35_000)

    scored = await ScoreStore(pool).recompute(ME)
    [row] = await rows(pool)
    s = scored[0][1]

    assert row["visit_start"] == T0 and row["visit_end"] == T0 + timedelta(seconds=50)
    assert row["score"] == s.score == 100
    assert row["reasons"] == list(s.reasons)
    assert "fetched a file only a tarpit listing names (+15)" in row["reasons"]
    assert row["bait_kinds"] == ["api_key", "decoy_file", "tarpit"]
    assert row["events"] == 3
    assert (row["pace"], row["pace_median_s"]) == ("llm", 6.0)
    assert row["first_bait"] == T0 + timedelta(seconds=6) and row["time_to_first_bait_s"] == 6.0
    assert (row["tarpit_requests"], row["tarpit_ms"]) == (2, 65_000)


async def test_visits_get_one_row_each(pool):
    await add_event(pool, "decoy_hit", 0, decoy="env_file")
    await add_event(pool, "decoy_hit", 3 * 3600, decoy="sql_dump")   # 3 h later: a new visit
    await ScoreStore(pool).recompute(ME)
    assert [r["visit_start"] for r in await rows(pool)] == [T0, T0 + timedelta(hours=3)]


async def test_recompute_replaces_old_rows_when_visits_merge(pool):
    store = ScoreStore(pool)
    await add_event(pool, "decoy_hit", 0, decoy="env_file")
    await add_event(pool, "decoy_hit", 50 * 60, decoy="sql_dump")
    await store.recompute(ME)
    assert len(await rows(pool)) == 2

    await add_event(pool, "decoy_hit", 25 * 60, decoy="config_backup")   # arrives late, bridges the gap
    await store.recompute(ME)
    [row] = await rows(pool)
    assert row["visit_start"] == T0 and row["reasons"][0] == "3 decoys (+30)"


async def test_other_sessions_rows_are_left_alone(pool):
    await add_event(pool, "decoy_hit", 0, session=OTHER, decoy="env_file")
    await add_event(pool, "decoy_hit", 0, decoy="env_file")
    await ScoreStore(pool).recompute(OTHER)
    await ScoreStore(pool).recompute(ME)
    await add_event(pool, "honeytoken_used", 5)
    await ScoreStore(pool).recompute(ME)
    assert [r["score"] for r in await rows(pool, OTHER)] == [10]
    assert [r["score"] for r in await rows(pool, ME)] == [50]


async def test_canary_reflected_elsewhere_is_credited_to_the_origin_visit(pool):
    await add_event(pool, "decoy_hit", 0, decoy="admin_login", canary="c1canary0001")
    await add_event(pool, "canary_reflected", 40, session=OTHER, canary="c1canary0001", origin=ME)
    await ScoreStore(pool).recompute(ME)
    [row] = await rows(pool)
    assert "canary reflected (+30)" in row["reasons"] and row["events"] == 2
    assert row["visit_end"] == T0     # the other session's request did not extend the visit


async def test_weights_and_gap_are_used(pool):
    await add_event(pool, "decoy_hit", 0, decoy="env_file")
    await add_event(pool, "decoy_hit", 120, decoy="sql_dump")
    store = ScoreStore(pool, Weights(decoy=3), gap=timedelta(minutes=1))
    await store.recompute(ME)
    assert [r["score"] for r in await rows(pool)] == [3, 3]


async def test_tarpit_only_session_is_scored(pool):
    await add_tarpit(pool, "/backup/", 0)
    await ScoreStore(pool).recompute(ME)
    [row] = await rows(pool)
    assert row["bait_kinds"] == ["tarpit"] and row["time_to_first_bait_s"] == 0.0 and row["pace"] is None


async def test_recompute_waits_for_the_session_lock(pool):
    await add_event(pool, "decoy_hit", 0, decoy="env_file")
    holder = await asyncpg.connect(DSN)
    try:
        tr = holder.transaction()
        await tr.start()
        await holder.execute("SELECT pg_advisory_xact_lock($1, hashtext($2))", LOCK_SPACE, ME)

        blocked = asyncio.create_task(ScoreStore(pool).recompute(ME))
        other = await asyncio.wait_for(ScoreStore(pool).recompute(OTHER), 2)   # another session: not blocked
        assert other == []
        await asyncio.sleep(0.3)
        assert not blocked.done()

        await tr.rollback()                     # releases the lock
        assert len(await asyncio.wait_for(blocked, 2)) == 1
    finally:
        await holder.close()


async def test_concurrent_writers_end_with_a_score_that_saw_every_row(pool):
    # Each writer stores one event and recomputes, all at once. Without the lock a
    # recompute that read early could commit last and drop the others' events.
    store = ScoreStore(pool)
    decoys = [f"decoy_{i}" for i in range(12)]

    async def writer(i: int) -> None:
        await add_event(pool, "decoy_hit", i, decoy=decoys[i])
        await store.recompute(ME)

    for _ in range(3):
        async with pool.acquire() as conn:
            await conn.execute("TRUNCATE snare_events, session_scores")
        await asyncio.gather(*(writer(i) for i in range(len(decoys))))
        [row] = await rows(pool)
        assert row["reasons"][0] == "12 decoys (+120)" and row["events"] == 12
