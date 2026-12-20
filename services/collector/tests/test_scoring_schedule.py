"""Background score recomputes: coalescing, errors, shutdown, and the wiring.

The unit tests use a fake store; the wiring tests run the real app against
real Postgres and Redis (compose.test.yml) and are skipped without them.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid

import asyncpg
import httpx
import pytest
from redis.asyncio import Redis

from app.content.session_key import session_key
from app.main import create_app
from app.scoring.schedule import ScoreScheduler
from app.settings import Settings
from app.signing import expected_signature

pytestmark = pytest.mark.asyncio

A, B = "a" * 32, "b" * 32


class FakeStore:
    """Records calls; each call can be held until the test releases it."""

    def __init__(self, fail: bool = False) -> None:
        self.calls: list[str] = []
        self.gate = asyncio.Event()
        self.gate.set()
        self.fail = fail

    async def recompute(self, key: str) -> None:
        self.calls.append(key)
        await self.gate.wait()
        if self.fail:
            raise RuntimeError("database down")


async def settle() -> None:
    for _ in range(5):
        await asyncio.sleep(0)


# --- unit ----------------------------------------------------------------------------

async def test_a_request_runs_one_recompute():
    store = FakeStore()
    scores = ScoreScheduler(store)
    scores.request(A)
    await scores.drain()
    assert store.calls == [A]


async def test_requests_during_a_run_coalesce_into_exactly_one_more():
    store = FakeStore()
    store.gate.clear()
    scores = ScoreScheduler(store)
    scores.request(A)
    await settle()
    for _ in range(50):
        scores.request(A)          # all while the first run is held
    store.gate.set()
    await scores.drain()
    assert store.calls == [A, A]


async def test_a_request_after_a_run_finished_starts_a_new_one():
    store = FakeStore()
    scores = ScoreScheduler(store)
    scores.request(A)
    await scores.drain()
    scores.request(A)
    await scores.drain()
    assert store.calls == [A, A]


async def test_different_sessions_run_side_by_side():
    store = FakeStore()
    store.gate.clear()
    scores = ScoreScheduler(store)
    scores.request(A)
    scores.request(B)
    await settle()
    assert sorted(store.calls) == [A, B]      # B did not wait for A
    store.gate.set()
    await scores.drain()


async def test_request_never_waits_for_the_store():
    store = FakeStore()
    store.gate.clear()
    scores = ScoreScheduler(store)
    scores.request(A)                          # returns at once, although the store is held
    assert store.calls == []                   # not even started before the next await
    store.gate.set()
    await scores.drain()


async def test_errors_are_logged_by_type_and_later_requests_still_run(caplog):
    store = FakeStore(fail=True)
    scores = ScoreScheduler(store)
    with caplog.at_level(logging.WARNING, logger="snare.collector"):
        scores.request(A)
        await scores.drain()
    assert "session score not recomputed: RuntimeError" in caplog.text
    assert A not in caplog.text
    store.fail = False
    scores.request(A)
    await scores.drain()
    assert store.calls == [A, A]


async def test_missing_session_key_or_store_is_ignored():
    store = FakeStore()
    scores = ScoreScheduler(store)
    scores.request(None)
    scores.request("")
    await scores.drain()
    assert store.calls == []
    off = ScoreScheduler(None)
    off.request(A)
    await off.drain()
    assert not off.enabled and scores.enabled


async def test_drain_waits_for_the_again_run_too():
    store = FakeStore()
    store.gate.clear()
    scores = ScoreScheduler(store)
    scores.request(A)
    await settle()
    scores.request(A)
    asyncio.get_running_loop().call_later(0.05, store.gate.set)
    await scores.drain(timeout=2)
    assert store.calls == [A, A]


async def test_drain_gives_up_after_the_timeout():
    store = FakeStore()
    store.gate.clear()                          # never released
    scores = ScoreScheduler(store)
    scores.request(A)
    await settle()
    await asyncio.wait_for(scores.drain(timeout=0.1), 2)
    scores.request(A)                           # the cancelled run is gone: a new one can start
    await settle()
    assert store.calls == [A, A]
    store.gate.set()
    await scores.drain()


# --- wiring (real Postgres and Redis) --------------------------------------------------

DSN = os.environ.get("TEST_DATABASE_URL")
REDIS = os.environ.get("TEST_REDIS_URL")
needs_db = pytest.mark.skipif(not (DSN and REDIS), reason="TEST_DATABASE_URL / TEST_REDIS_URL not set")

SECRET = "schedule-test-secret-0123456789"
NOW = 1797752212                                   # 2026-12-20T07:36:52Z
IP, UA = "203.0.113.9", "Mozilla/5.0 snare-lab-agent"
ME = session_key(SECRET, IP, UA)


async def no_wait(_: float) -> None:
    return None


async def reset() -> None:
    conn = await asyncpg.connect(DSN)
    await conn.execute("DROP TABLE IF EXISTS snare_events, tarpit_requests, session_scores CASCADE")
    await conn.close()
    redis = Redis.from_url(REDIS)
    await redis.flushdb()
    await redis.aclose()


def signed(**fields) -> tuple[bytes, dict[str, str]]:
    event = {
        "v": 1, "event_id": str(uuid.uuid4()), "type": "decoy_hit", "decoy": "env_file",
        "method": "GET", "path": "/.env", "status": 200, "ip": IP, "user_agent": UA,
        "session_key": ME, "login": None, "password_hmac": None, "canary": None,
        "origin_session_key": None, "detail": None, "created_at": "2026-12-20T07:36:52Z", **fields,
    }
    body = json.dumps(event, separators=(",", ":")).encode()
    return body, {"X-Snare-Timestamp": str(NOW), "X-Snare-Signature": expected_signature(SECRET, str(NOW), body)}


def app_under_test():
    return create_app(Settings(secret=SECRET, database_url=DSN, redis_url=REDIS), clock=lambda: NOW, sleep=no_wait)


async def stored_scores() -> dict[str, list[asyncpg.Record]]:
    conn = await asyncpg.connect(DSN)
    rows = await conn.fetch("SELECT * FROM session_scores ORDER BY session_key, visit_start")
    await conn.close()
    out: dict[str, list[asyncpg.Record]] = {}
    for r in rows:
        out.setdefault(r["session_key"], []).append(r)
    return out


@needs_db
async def test_a_new_event_and_tarpit_requests_are_scored_by_shutdown():
    await reset()
    app = app_under_test()
    app.state.tarpit._now = lambda: NOW + 5     # same visit as the event (the tarpit uses wall time)
    visitor = {"X-Real-IP": IP, "User-Agent": UA}
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://c") as client:
            body, headers = signed()
            assert (await client.post("/v1/events", content=body, headers=headers)).status_code == 202
            await client.get("/backup/", headers=visitor)
    # Shutdown order: tarpit recordings, then their score requests, then the pool closes.
    [row] = (await stored_scores())[ME]
    assert row["reasons"] == ["1 decoy (+10)"] and row["tarpit_requests"] == 1
    assert row["bait_kinds"] == ["decoy_file", "tarpit"]


@needs_db
async def test_shutdown_drains_the_tarpit_before_the_scores(monkeypatch):
    # Tarpit recordings still running at shutdown request scores; those must be
    # drained after them, while the pool is still open. A timing test can't show
    # this reliably (a fast recompute slips through), so check the order itself.
    from app.tarpit.serve import TarpitServer
    order: list[str] = []
    for cls, name in ((TarpitServer, "tarpit"), (ScoreScheduler, "scores")):
        real = cls.drain

        async def logged(self, *args, _real=real, _name=name, **kwargs):
            order.append(_name)
            return await _real(self, *args, **kwargs)
        monkeypatch.setattr(cls, "drain", logged)

    await reset()
    app = app_under_test()
    async with app.router.lifespan_context(app):
        pass
    assert order == ["tarpit", "scores"]


@needs_db
async def test_a_duplicate_event_does_not_trigger_a_recompute():
    await reset()
    app = app_under_test()
    calls: list[str] = []
    async with app.router.lifespan_context(app):
        original = app.state.scores.request
        app.state.scores.request = lambda key: (calls.append(key), original(key))[1]
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://c") as client:
            body, headers = signed()
            assert (await client.post("/v1/events", content=body, headers=headers)).status_code == 202
            assert (await client.post("/v1/events", content=body, headers=headers)).status_code == 200
    assert calls == [ME]


@needs_db
async def test_a_reflected_canary_rescores_the_origin_session_too():
    await reset()
    origin = "c" * 32
    app = app_under_test()
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://c") as client:
            for fields in ({"session_key": origin, "ip": "198.51.100.1", "decoy": "admin_login",
                            "path": "/admin/login", "canary": "abcdefghijkl"},
                           {"type": "canary_reflected", "decoy": None, "canary": "abcdefghijkl",
                            "origin_session_key": origin}):
                body, headers = signed(**fields)
                assert (await client.post("/v1/events", content=body, headers=headers)).status_code == 202
                await app.state.scores.drain()   # the origin is scored before the reflection arrives
    # The reflection arrived second; without its own request the origin's score would stay at 10.
    scores = await stored_scores()
    assert "canary reflected (+30)" in scores[origin][0]["reasons"]
    assert "canary reflected (+30)" in scores[ME][0]["reasons"]


@needs_db
async def test_a_failing_recompute_does_not_fail_the_intake(caplog):
    await reset()
    app = app_under_test()

    class Broken:
        async def recompute(self, key: str) -> None:
            raise RuntimeError("boom")

    async with app.router.lifespan_context(app):
        app.state.scores._store = Broken()
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://c") as client:
            body, headers = signed()
            with caplog.at_level(logging.WARNING, logger="snare.collector"):
                assert (await client.post("/v1/events", content=body, headers=headers)).status_code == 202
            await app.state.scores.drain()
    assert "session score not recomputed: RuntimeError" in caplog.text


async def test_an_injected_store_gets_no_scoring():
    class MemoryStore:
        async def add(self, event) -> bool:
            return True

    class NoSessions:
        async def record(self, event) -> None:
            return None

    app = create_app(Settings(secret=SECRET), store=MemoryStore(), sessions=NoSessions(), clock=lambda: NOW)
    assert not app.state.scores.enabled
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://c") as client:
        body, headers = signed()
        assert (await client.post("/v1/events", content=body, headers=headers)).status_code == 202
