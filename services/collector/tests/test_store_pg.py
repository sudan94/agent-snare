"""PostgresEventStore against a real Postgres.

Needs TEST_DATABASE_URL; the compose file in this folder sets it:

    docker compose -f compose.test.yml run --rm --build tests

Without it these tests are skipped (the plain `docker run ... pytest` has no Postgres).
Every test starts from an empty database: the table is dropped and recreated.
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime
from uuid import UUID, uuid4

import asyncpg
import httpx
import pytest
import pytest_asyncio

from app.main import create_app
from app.models import Event
from app.settings import Settings
from app.signing import expected_signature
from app.store_pg import COLUMNS, PostgresEventStore

DSN = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="TEST_DATABASE_URL not set (run via compose.test.yml)")

SECRET = "store-test-secret-0123456789"

BASE = {
    "v": 1, "event_id": "0b6f2c1e-8a4d-4f7e-9c3b-2d5a6e7f8091", "type": "decoy_hit", "decoy": "config_backup",
    "method": "GET", "path": "/config.php.bak", "status": 200, "ip": "203.0.113.7",
    "user_agent": "Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent", "session_key": "5cb778ad636466c01b7cc404e9ab3abb",
    "login": None, "password_hmac": None, "canary": "kwbdv6tqniuj", "origin_session_key": None, "detail": None,
    "created_at": "2026-12-20T07:36:52Z",
}


def event(**changes) -> Event:
    return Event.model_validate_json(json.dumps(BASE | changes))


async def reset() -> None:
    conn = await asyncpg.connect(DSN)
    try:
        await conn.execute("DROP TABLE IF EXISTS snare_events")
    finally:
        await conn.close()


@pytest_asyncio.fixture
async def store():
    await reset()
    store = await PostgresEventStore.connect(DSN)
    yield store
    await store.close()


async def rows() -> list[dict]:
    conn = await asyncpg.connect(DSN)
    try:
        return [dict(r) for r in await conn.fetch("SELECT * FROM snare_events ORDER BY created_at")]
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_a_new_event_is_stored_with_every_field(store):
    e = event(user_agent='Agent/1.0 "quoted" \u00fc', login="admin", password_hmac="a" * 64,
              origin_session_key="0123456789abcdef0123456789abcdef", detail="canary from robots, in path")

    assert await store.add(e) is True

    [row] = await rows()
    for name in COLUMNS:
        assert row[name] == getattr(e, name), name
    assert row["created_at"] == datetime(2026, 12, 20, 7, 36, 52, tzinfo=UTC)
    assert row["received_at"] is not None


@pytest.mark.asyncio
async def test_nulls_stay_null(store):
    e = event(decoy=None, ip=None, user_agent=None, session_key=None, canary=None)

    await store.add(e)

    [row] = await rows()
    assert [row[k] for k in ("decoy", "ip", "user_agent", "session_key", "canary")] == [None] * 5


@pytest.mark.asyncio
async def test_a_duplicate_is_reported_and_the_first_copy_wins(store):
    assert await store.add(event()) is True

    # Same event_id, different content: never overwrites what was stored.
    assert await store.add(event(path="/changed")) is False

    [row] = await rows()
    assert row["path"] == "/config.php.bak"


@pytest.mark.asyncio
async def test_concurrent_copies_of_one_event_are_stored_once(store):
    results = await asyncio.gather(*(store.add(event()) for _ in range(10)))

    assert results.count(True) == 1
    assert len(await rows()) == 1


@pytest.mark.asyncio
async def test_different_events_are_all_stored(store):
    ids = [str(uuid4()) for _ in range(5)]

    assert all([await store.add(event(event_id=i)) for i in ids])

    assert sorted(str(r["event_id"]) for r in await rows()) == sorted(ids)


@pytest.mark.asyncio
async def test_the_schema_can_be_applied_again_and_by_several_processes_at_once():
    await reset()

    # Like several collector workers starting at the same moment against an empty DB.
    stores = await asyncio.gather(*(PostgresEventStore.connect(DSN) for _ in range(4)))
    again = await PostgresEventStore.connect(DSN)
    try:
        assert await again.add(event()) is True
    finally:
        for s in [*stores, again]:
            await s.close()


@pytest.mark.asyncio
async def test_the_database_rejects_what_the_model_would_reject(store):
    # Defence in depth: even a bypassed model can't store an unknown type or status.
    conn = await asyncpg.connect(DSN)
    try:
        for column, value in (("type", "drop_tables"), ("status", 42), ("v", 2)):
            values = {name: getattr(event(event_id=str(uuid4())), name) for name in COLUMNS} | {column: value}
            with pytest.raises(asyncpg.CheckViolationError):
                await conn.execute(
                    f"INSERT INTO snare_events ({', '.join(COLUMNS)}) "
                    f"VALUES ({', '.join(f'${i}' for i in range(1, len(COLUMNS) + 1))})",
                    *values.values(),
                )
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_intake_end_to_end_into_postgres(store):
    # httpx's ASGI transport runs the app on this test's event loop, which the
    # asyncpg pool is bound to (the sync TestClient would use a different loop).
    app = create_app(Settings(secret=SECRET), store=store, clock=lambda: 1797752212)
    body = json.dumps(BASE, separators=(",", ":")).encode()
    headers = {"X-Snare-Timestamp": "1797752212",
               "X-Snare-Signature": expected_signature(SECRET, "1797752212", body)}

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://collector") as client:
        first = await client.post("/v1/events", content=body, headers=headers)
        second = await client.post("/v1/events", content=body, headers=headers)

    assert (first.status_code, second.status_code) == (202, 200)
    [row] = await rows()
    assert row["event_id"] == UUID(BASE["event_id"])


@pytest.mark.asyncio
async def test_the_app_opens_postgres_at_startup_and_closes_it_at_shutdown():
    await reset()
    # No injected store: the app builds its own from DATABASE_URL, like in production.
    app = create_app(Settings(secret=SECRET, database_url=DSN), clock=lambda: 1797752212)
    body = json.dumps(BASE, separators=(",", ":")).encode()
    headers = {"X-Snare-Timestamp": "1797752212",
               "X-Snare-Signature": expected_signature(SECRET, "1797752212", body)}

    # ASGITransport doesn't run the lifespan; run it ourselves, as uvicorn would.
    async with app.router.lifespan_context(app):
        store = app.state.store
        assert isinstance(store, PostgresEventStore)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://collector") as client:
            assert (await client.post("/v1/events", content=body, headers=headers)).status_code == 202

    assert store._pool.is_closing()
    [row] = await rows()
    assert row["event_id"] == UUID(BASE["event_id"])


@pytest.mark.asyncio
async def test_an_unreachable_database_fails_startup():
    app = create_app(Settings(secret=SECRET, database_url="postgresql://snare:x@postgres:1/snare_test"))

    with pytest.raises(OSError):
        async with app.router.lifespan_context(app):
            pass
