"""python -m app.scoring.rescore against real Postgres (compose.test.yml); skipped without."""

from __future__ import annotations

import asyncio
import os
import re
import uuid
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest
import pytest_asyncio

from app.scoring.rescore import main, rescore_all
from app.scoring.store import ScoreStore
from app.store_pg import apply_schema

DSN = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="TEST_DATABASE_URL not set")

SECRET = "rescore-test-secret-0123456789"
A, B, C, GONE = "a" * 32, "b" * 32, "c" * 32, "d" * 32
T0 = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)


async def seed() -> None:
    """A: 2 visits (decoys 3 h apart). B: one decoy. C: tarpit only. GONE: a stale score row, no data."""
    conn = await asyncpg.connect(DSN)
    await conn.execute("DROP TABLE IF EXISTS snare_events, tarpit_requests, session_scores CASCADE")
    await apply_schema(conn)
    for key, decoy, hours in ((A, "env_file", 0), (A, "sql_dump", 3), (B, "env_file", 0)):
        await conn.execute(
            "INSERT INTO snare_events (event_id, v, type, decoy, method, path, status, session_key, created_at) "
            "VALUES ($1, 1, 'decoy_hit', $2, 'GET', '/x', 200, $3, $4)",
            uuid.uuid4(), decoy, key, T0 + timedelta(hours=hours))
    await conn.execute(  # an event without a session key is not a session
        "INSERT INTO snare_events (event_id, v, type, method, path, status, created_at) "
        "VALUES ($1, 1, 'robots_fetch', 'GET', '/robots.txt', 200, $2)", uuid.uuid4(), T0)
    await conn.execute(
        "INSERT INTO tarpit_requests (session_key, area, method, path, status, bytes_sent, dripped, finished, "
        "started_at, duration_ms) VALUES ($1, '/backup/', 'GET', '/backup/', 200, 10, true, true, $2, 20000)", C, T0)
    await conn.execute(
        "INSERT INTO session_scores (session_key, visit_start, visit_end, score, reasons, bait_kinds, events, "
        "tarpit_requests, tarpit_ms) VALUES ($1, $2, $2, 50, '{}', '{}', 1, 0, 0)", GONE, T0)
    await conn.close()


async def scores() -> dict[str, list[int]]:
    conn = await asyncpg.connect(DSN)
    rows = await conn.fetch("SELECT session_key, score FROM session_scores ORDER BY session_key, visit_start")
    await conn.close()
    out: dict[str, list[int]] = {}
    for r in rows:
        out.setdefault(r["session_key"], []).append(r["score"])
    return out


@pytest_asyncio.fixture
async def pool():
    pool = await asyncpg.create_pool(DSN, min_size=1, max_size=2)
    yield pool
    await pool.close()


@pytest.mark.asyncio
async def test_rescore_all_scores_every_session_and_removes_stale_rows(pool):
    await seed()
    assert await rescore_all(pool, ScoreStore(pool)) == (4, 4)    # A, B, C, GONE; visits 2 + 1 + 1 + 0
    assert await scores() == {A: [10, 10], B: [10], C: [0]}


@pytest.mark.asyncio
async def test_rescore_is_repeatable(pool):
    await seed()
    store = ScoreStore(pool)
    await rescore_all(pool, store)
    first = await scores()
    assert await rescore_all(pool, store) == (3, 4)               # GONE has no rows left to find
    assert await scores() == first


def env(**extra: str) -> dict[str, str]:
    return {"SNARE_SECRET": SECRET, "DATABASE_URL": DSN, **extra}


def test_main_uses_env_weights_and_gap_and_prints_counts_only(capsys):
    # main() runs its own event loop, so this test is a plain (sync) one.
    asyncio.run(seed())
    assert main(env(SNARE_SCORE_DECOY="7", SNARE_VISIT_GAP_MINUTES="600")) == 0
    out = capsys.readouterr().out
    assert out == "rescored 4 session keys, 3 visits stored\n"   # 10 h gap: A's two decoys are one visit
    assert A not in out
    assert asyncio.run(scores()) == {A: [14], B: [7], C: [0]}


def test_main_refuses_a_bad_configuration(capsys):
    assert main({"SNARE_SECRET": SECRET}) == 2
    assert "DATABASE_URL must be set" in capsys.readouterr().err
    assert main({"SNARE_SECRET": "short", "DATABASE_URL": DSN}) == 2
    assert main(env(SNARE_SCORE_PACE="500")) == 2
    assert "SNARE_SCORE_PACE" in capsys.readouterr().err


def test_main_reports_an_unreachable_database_without_the_password(capsys):
    assert main(env(DATABASE_URL="postgresql://snare:hunter2-not-real@127.0.0.1:1/snare")) == 1
    err = capsys.readouterr().err
    # The error type and nothing else: a driver message could quote the connection string.
    assert re.fullmatch(r"rescore: database error \(\w+\)\n", err) and "hunter2" not in err


def test_main_creates_the_score_table_on_an_older_database(capsys):
    asyncio.run(seed())

    async def drop() -> None:
        conn = await asyncpg.connect(DSN)
        await conn.execute("DROP TABLE session_scores CASCADE")   # as before v0.6 (its view goes too)
        await conn.close()
    asyncio.run(drop())
    assert main(env()) == 0
    assert asyncio.run(scores()) == {A: [10, 10], B: [10], C: [0]}
