"""Test doubles shared by several test files."""

from __future__ import annotations

from redis.exceptions import ConnectionError as RedisConnectionError

from app.models import Event


class FakeSessions:
    """Stands in for SessionTracker. fail=True raises a Redis error, fail=<exception class> raises that."""

    def __init__(self, fail: bool | type[Exception] = False) -> None:
        self.recorded: list[Event] = []
        self._fail = fail

    async def record(self, event: Event) -> None:
        if self._fail is True:
            raise RedisConnectionError("redis is down")
        if self._fail:
            raise self._fail("unexpected")
        self.recorded.append(event)
