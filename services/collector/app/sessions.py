"""Per-session state in Redis: a small, fast summary next to the full event log in Postgres.

One hash per session, key "snare:session:<session_key>":

    events          number of events stored for this session
    first_seen      earliest created_at (unix seconds)
    last_seen       latest created_at (unix seconds)
    type:<type>     events of that type, e.g. type:decoy_hit

The key expires ttl_seconds after the session's last event (a sliding window):
Postgres keeps the history, Redis only what is "live". No IP or user agent is
copied here; that personal data stays in one place.

record() must be called once per NEW event: the caller filters duplicates
(intake only calls it when the store answered "new").
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from redis.asyncio import Redis

from app.models import Event

KEY_PREFIX = "snare:session:"
DEFAULT_TTL_SECONDS = 24 * 3600

# One Lua script = one atomic step inside Redis. Two events of the same session
# arriving at once can't interleave between "read first_seen" and "write it".
# Events can arrive out of order (Laravel sends after the response), so first/last
# are min/max of created_at, not "the first/last one we received".
_RECORD = """
local key = KEYS[1]
local at = tonumber(ARGV[1])
redis.call('HINCRBY', key, 'events', 1)
redis.call('HINCRBY', key, 'type:' .. ARGV[2], 1)
local first = tonumber(redis.call('HGET', key, 'first_seen'))
if first == nil or at < first then redis.call('HSET', key, 'first_seen', ARGV[1]) end
local last = tonumber(redis.call('HGET', key, 'last_seen'))
if last == nil or at > last then redis.call('HSET', key, 'last_seen', ARGV[1]) end
redis.call('EXPIRE', key, ARGV[3])
return 1
"""


class SessionRecorder(Protocol):
    """What the intake needs; tests inject a fake."""

    async def record(self, event: Event) -> None: ...


@dataclass(frozen=True)
class SessionState:
    session_key: str
    events: int
    first_seen: datetime
    last_seen: datetime
    types: dict[str, int]


class SessionTracker:
    def __init__(self, redis: Redis, ttl_seconds: int = DEFAULT_TTL_SECONDS) -> None:
        if ttl_seconds < 1:
            raise ValueError("ttl_seconds must be at least 1")
        self._redis = redis
        self._ttl = ttl_seconds
        # register_script sends EVALSHA (just the hash) and loads the script only when Redis doesn't know it yet.
        self._record = redis.register_script(_RECORD)

    async def record(self, event: Event) -> None:
        if event.session_key is None:
            return  # nothing to group it by
        await self._record(
            keys=[KEY_PREFIX + event.session_key],
            args=[int(event.created_at.timestamp()), event.type, self._ttl],
        )

    async def get(self, session_key: str) -> SessionState | None:
        data = await self._redis.hgetall(KEY_PREFIX + session_key)
        if not data:
            return None
        data = {_text(k): _text(v) for k, v in data.items()}
        return SessionState(
            session_key=session_key,
            events=int(data["events"]),
            first_seen=datetime.fromtimestamp(int(data["first_seen"]), UTC),
            last_seen=datetime.fromtimestamp(int(data["last_seen"]), UTC),
            types={k.removeprefix("type:"): int(v) for k, v in data.items() if k.startswith("type:")},
        )


def _text(value: bytes | str) -> str:
    # Works whether the client was created with decode_responses or not.
    return value.decode() if isinstance(value, bytes) else value
