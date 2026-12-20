"""SessionTracker against a real Redis.

Needs TEST_REDIS_URL; compose.test.yml sets it:

    docker compose -f compose.test.yml run --rm --build tests

Skipped without it. Every test starts from an empty Redis database.
"""

from __future__ import annotations

import asyncio
import json
import os
from datetime import UTC, datetime

import pytest
import pytest_asyncio
from redis.asyncio import Redis

from app.models import Event
from app.sessions import KEY_PREFIX, SessionTracker

URL = os.environ.get("TEST_REDIS_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_REDIS_URL not set (run via compose.test.yml)")

S1 = "5cb778ad636466c01b7cc404e9ab3abb"
S2 = "0123456789abcdef0123456789abcdef"
TTL = 3600

BASE = {
    "v": 1, "event_id": "0b6f2c1e-8a4d-4f7e-9c3b-2d5a6e7f8091", "type": "decoy_hit", "decoy": "config_backup",
    "method": "GET", "path": "/config.php.bak", "status": 200, "ip": "203.0.113.7",
    "user_agent": "Mozilla/5.0 snare-lab-agent", "session_key": S1,
    "login": None, "password_hmac": None, "canary": None, "origin_session_key": None, "detail": None,
    "created_at": "2026-12-20T07:36:52Z",
}


def event(**changes) -> Event:
    return Event.model_validate_json(json.dumps(BASE | changes))


def at(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


@pytest_asyncio.fixture
async def redis():
    client = Redis.from_url(URL)
    await client.flushdb()
    yield client
    await client.aclose()


@pytest.fixture
def tracker(redis):
    return SessionTracker(redis, ttl_seconds=TTL)


@pytest.mark.asyncio
async def test_the_first_event_starts_a_session(tracker, redis):
    await tracker.record(event())

    state = await tracker.get(S1)
    assert state.events == 1
    assert state.first_seen == state.last_seen == at("2026-12-20T07:36:52Z")
    assert state.types == {"decoy_hit": 1}
    assert TTL - 5 <= await redis.ttl(KEY_PREFIX + S1) <= TTL


@pytest.mark.asyncio
async def test_counts_and_first_last_seen_even_when_events_arrive_out_of_order(tracker):
    for created_at, type_ in [("2026-12-20T07:40:00Z", "decoy_hit"),
                              ("2026-12-20T07:36:52Z", "robots_fetch"),   # earlier, but arrives later
                              ("2026-12-20T07:45:10Z", "canary_reflected"),
                              ("2026-12-20T07:41:00Z", "decoy_hit")]:
        await tracker.record(event(created_at=created_at, type=type_))

    state = await tracker.get(S1)
    assert state.events == 4
    assert state.first_seen == at("2026-12-20T07:36:52Z")
    assert state.last_seen == at("2026-12-20T07:45:10Z")
    assert state.types == {"decoy_hit": 2, "robots_fetch": 1, "canary_reflected": 1}


@pytest.mark.asyncio
async def test_sessions_are_kept_apart(tracker):
    await tracker.record(event())
    await tracker.record(event(session_key=S2, type="honeytoken_used"))
    await tracker.record(event(session_key=S2, type="honeytoken_used"))

    assert (await tracker.get(S1)).events == 1
    assert (await tracker.get(S2)).types == {"honeytoken_used": 2}


@pytest.mark.asyncio
async def test_each_event_renews_the_ttl(tracker, redis):
    await tracker.record(event())
    await redis.expire(KEY_PREFIX + S1, 10)   # as if the session had gone quiet

    await tracker.record(event(created_at="2026-12-20T08:00:00Z"))

    assert await redis.ttl(KEY_PREFIX + S1) > 10


@pytest.mark.asyncio
async def test_an_expired_session_is_gone(tracker, redis):
    await tracker.record(event())
    await redis.pexpire(KEY_PREFIX + S1, 1)
    await asyncio.sleep(0.05)

    assert await tracker.get(S1) is None


@pytest.mark.asyncio
async def test_events_without_a_session_key_are_ignored(tracker, redis):
    await tracker.record(event(session_key=None))

    assert await redis.dbsize() == 0


@pytest.mark.asyncio
async def test_concurrent_events_are_all_counted(tracker):
    # 50 updates of one session at once: the Lua script makes each one atomic.
    await asyncio.gather(*(
        tracker.record(event(created_at=f"2026-12-20T07:{m:02d}:00Z")) for m in range(50)
    ))

    state = await tracker.get(S1)
    assert state.events == 50
    assert state.first_seen == at("2026-12-20T07:00:00Z")
    assert state.last_seen == at("2026-12-20T07:49:00Z")


@pytest.mark.asyncio
async def test_no_personal_data_is_copied_to_redis(tracker, redis):
    await tracker.record(event())

    fields = {k.decode() for k in await redis.hkeys(KEY_PREFIX + S1)}
    assert fields == {"events", "first_seen", "last_seen", "type:decoy_hit"}
    values = b" ".join(await redis.hvals(KEY_PREFIX + S1))
    assert b"203.0.113.7" not in values and b"snare-lab-agent" not in values


@pytest.mark.asyncio
async def test_unknown_session_is_none(tracker):
    assert await tracker.get(S2) is None


def test_ttl_must_be_positive():
    with pytest.raises(ValueError):
        SessionTracker(Redis(), ttl_seconds=0)
