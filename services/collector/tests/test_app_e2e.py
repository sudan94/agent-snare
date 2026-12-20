"""The real app wiring: lifespan opens Postgres and Redis from the settings,
intake stores the event and updates the session, shutdown closes both.

Needs TEST_DATABASE_URL and TEST_REDIS_URL (compose.test.yml); skipped without.
"""

from __future__ import annotations

import json
import os

import asyncpg
import httpx
import pytest
from redis.asyncio import Redis

from app.main import create_app
from app.sessions import SessionTracker
from app.settings import Settings
from app.signing import expected_signature
from app.store_pg import PostgresEventStore

DSN = os.environ.get("TEST_DATABASE_URL")
REDIS = os.environ.get("TEST_REDIS_URL")
pytestmark = pytest.mark.skipif(not (DSN and REDIS), reason="TEST_DATABASE_URL / TEST_REDIS_URL not set")

SECRET = "e2e-test-secret-0123456789"
NOW = 1797752212
SESSION = "5cb778ad636466c01b7cc404e9ab3abb"
EVENT = {
    "v": 1, "event_id": "0b6f2c1e-8a4d-4f7e-9c3b-2d5a6e7f8091", "type": "decoy_hit", "decoy": "config_backup",
    "method": "GET", "path": "/config.php.bak", "status": 200, "ip": "203.0.113.7",
    "user_agent": "Mozilla/5.0 snare-lab-agent", "session_key": SESSION,
    "login": None, "password_hmac": None, "canary": None, "origin_session_key": None, "detail": None,
    "created_at": "2026-12-20T07:36:52Z",
}


async def reset() -> None:
    conn = await asyncpg.connect(DSN)
    await conn.execute("DROP TABLE IF EXISTS snare_events CASCADE")
    await conn.close()
    redis = Redis.from_url(REDIS)
    await redis.flushdb()
    await redis.aclose()


def signed(event: dict) -> tuple[bytes, dict]:
    body = json.dumps(event, separators=(",", ":")).encode()
    return body, {"X-Snare-Timestamp": str(NOW), "X-Snare-Signature": expected_signature(SECRET, str(NOW), body)}


@pytest.mark.asyncio
async def test_startup_intake_and_shutdown_with_real_postgres_and_redis():
    await reset()
    app = create_app(Settings(secret=SECRET, database_url=DSN, redis_url=REDIS), clock=lambda: NOW)
    body, headers = signed(EVENT)

    # ASGITransport doesn't run the lifespan; run it ourselves, as uvicorn would.
    async with app.router.lifespan_context(app):
        store, sessions = app.state.store, app.state.sessions
        assert isinstance(store, PostgresEventStore) and isinstance(sessions, SessionTracker)
        # A hung Redis must not hang the intake: both timeouts are set.
        kwargs = sessions._redis.connection_pool.connection_kwargs
        assert kwargs["socket_timeout"] == kwargs["socket_connect_timeout"] == 1.0
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://collector") as client:
            first = await client.post("/v1/events", content=body, headers=headers)
            again = await client.post("/v1/events", content=body, headers=headers)   # retry
        state = await sessions.get(SESSION)

    assert (first.status_code, again.status_code) == (202, 200)
    assert state.events == 1 and state.types == {"decoy_hit": 1}   # the retry was not counted
    conn = await asyncpg.connect(DSN)
    assert await conn.fetchval("SELECT count(*) FROM snare_events") == 1
    await conn.close()
    assert store._pool.is_closing()   # shutdown closed the pool


@pytest.mark.asyncio
async def test_an_unreachable_postgres_fails_startup():
    app = create_app(Settings(secret=SECRET, database_url="postgresql://snare:x@postgres:1/snare_test",
                              redis_url=REDIS))
    with pytest.raises(OSError):
        async with app.router.lifespan_context(app):
            pass


@pytest.mark.asyncio
async def test_an_unreachable_redis_fails_startup_and_closes_postgres_again(monkeypatch):
    opened: list[PostgresEventStore] = []
    connect = PostgresEventStore.connect

    async def spy(dsn: str, **kwargs) -> PostgresEventStore:
        opened.append(await connect(dsn, **kwargs))
        return opened[-1]

    monkeypatch.setattr(PostgresEventStore, "connect", spy)
    app = create_app(Settings(secret=SECRET, database_url=DSN, redis_url="redis://redis:1/0"))

    with pytest.raises(Exception, match="(?i)connect"):
        async with app.router.lifespan_context(app):
            pass

    assert len(opened) == 1 and opened[0]._pool.is_closing()   # no leaked pool
