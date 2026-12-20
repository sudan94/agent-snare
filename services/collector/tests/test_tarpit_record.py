"""Tarpit recording against real Postgres and Redis, through the real app wiring.

Needs TEST_DATABASE_URL and TEST_REDIS_URL (compose.test.yml); skipped without.
"""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime

import asyncpg
import httpx
import pytest
from redis.asyncio import Redis

from app.content.session_key import session_key
from app.main import create_app
from app.sessions import SessionTracker
from app.settings import Settings
from app.signing import expected_signature
from app.tarpit.record import TarpitRecorder, TarpitVisit

DSN = os.environ.get("TEST_DATABASE_URL")
REDIS = os.environ.get("TEST_REDIS_URL")
pytestmark = pytest.mark.skipif(not (DSN and REDIS), reason="TEST_DATABASE_URL / TEST_REDIS_URL not set")

SECRET = "record-test-secret-0123456789"
NOW = 1797752212
IP, UA = "203.0.113.7", "Mozilla/5.0 snare-lab-agent"
SESSION = session_key(SECRET, IP, UA)


async def no_wait(_: float) -> None:
    return None


async def reset() -> None:
    conn = await asyncpg.connect(DSN)
    await conn.execute("DROP TABLE IF EXISTS snare_events; DROP TABLE IF EXISTS tarpit_requests")
    await conn.close()
    redis = Redis.from_url(REDIS)
    await redis.flushdb()
    await redis.aclose()


def signed_event() -> tuple[bytes, dict]:
    event = {
        "v": 1, "event_id": "0b6f2c1e-8a4d-4f7e-9c3b-2d5a6e7f8091", "type": "decoy_hit", "decoy": "config_backup",
        "method": "GET", "path": "/config.php.bak", "status": 200, "ip": IP, "user_agent": UA,
        "session_key": SESSION, "login": None, "password_hmac": None, "canary": None,
        "origin_session_key": None, "detail": None, "created_at": "2026-12-20T07:36:52Z",
    }
    body = json.dumps(event, separators=(",", ":")).encode()
    return body, {"X-Snare-Timestamp": str(NOW), "X-Snare-Signature": expected_signature(SECRET, str(NOW), body)}


@pytest.mark.asyncio
async def test_tarpit_requests_land_in_postgres_and_in_the_same_redis_session_as_the_events():
    await reset()
    app = create_app(Settings(secret=SECRET, database_url=DSN, redis_url=REDIS), clock=lambda: NOW, sleep=no_wait)
    body, headers = signed_event()
    visitor = {"X-Real-IP": IP, "User-Agent": UA}

    async with app.router.lifespan_context(app):
        assert isinstance(app.state.tarpit.recorder, TarpitRecorder)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://collector") as client:
            assert (await client.post("/v1/events", content=body, headers=headers)).status_code == 202
            listing = await client.get("/backup/", headers=visitor)
            await client.get("/api/v0/users", headers=visitor)
            await client.get("/old-admin/nope.txt", headers=visitor)
        sessions: SessionTracker = app.state.sessions
    # The lifespan has ended: its drain waited for the recordings before closing the pool.

    conn = await asyncpg.connect(DSN)
    rows = await conn.fetch("SELECT * FROM tarpit_requests")
    await conn.close()
    # Each visit is recorded by its own background task, so insert order (and id) is not request order.
    assert sorted((r["area"], r["path"], r["status"]) for r in rows) == [
        ("/api/v0/", "/api/v0/users", 200), ("/backup/", "/backup/", 200), ("/old-admin/", "/old-admin/nope.txt", 404)]
    assert {r["session_key"] for r in rows} == {SESSION}
    backup = next(r for r in rows if r["path"] == "/backup/")
    assert backup["bytes_sent"] == len(listing.content) and backup["dripped"] and backup["finished"]

    redis = Redis.from_url(REDIS)
    state = await SessionTracker(redis).get(SESSION)
    await redis.aclose()
    assert state.events == 1 and state.types == {"decoy_hit": 1}     # the event...
    assert state.tarpit_requests == 3                                # ...and the tarpit, one session
    assert state.tarpit_ms == sum(r["duration_ms"] for r in rows)
    assert sessions is not None


@pytest.mark.asyncio
async def test_a_tarpit_only_session_and_the_session_window():
    await reset()
    redis = Redis.from_url(REDIS)
    tracker = SessionTracker(redis, ttl_seconds=600)
    other = "0123456789abcdef0123456789abcdef"
    await tracker.record_tarpit(other, datetime(2026, 12, 20, 8, 0, tzinfo=UTC), 1500)
    await tracker.record_tarpit(other, datetime(2026, 12, 20, 7, 0, tzinfo=UTC), 2500)   # out of order
    state = await tracker.get(other)
    ttl = await redis.ttl("snare:session:" + other)
    await redis.aclose()
    assert (state.events, state.types, state.tarpit_requests, state.tarpit_ms) == (0, {}, 2, 4000)
    assert state.first_seen == datetime(2026, 12, 20, 7, 0, tzinfo=UTC)
    assert state.last_seen == datetime(2026, 12, 20, 8, 0, tzinfo=UTC)
    assert 0 < ttl <= 600


@pytest.mark.asyncio
async def test_an_aborted_visit_and_a_long_path_are_stored():
    await reset()
    from app.store_pg import PostgresEventStore
    store = await PostgresEventStore.connect(DSN)     # applies the schema
    try:
        visit = TarpitVisit(SESSION, "GET", "/backup/" + "x" * 3000, 404, 120, True, False,
                            datetime(2026, 12, 20, 7, 0, tzinfo=UTC), 2034)
        await TarpitRecorder(store.pool, None).record(visit)
        row = await store.pool.fetchrow("SELECT * FROM tarpit_requests")
    finally:
        await store.close()
    assert (row["finished"], row["dripped"], row["duration_ms"], len(row["path"])) == (False, True, 2034, 2048)
