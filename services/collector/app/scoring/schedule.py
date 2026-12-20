"""Recompute scores in the background, at most one run per session key at a time.

    scores.request(session_key)   # after a new event or tarpit row; never raises, never waits

Intake and the tarpit only call request(): the recompute runs in its own task,
so a slow or failing database never delays an answer.

Coalescing: while a session key is being recomputed, any number of further
requests for it set one "again" flag, and exactly one more run follows (the
running one may have read before the newest row was committed). A scanner
sending 1000 requests to the tarpit causes a handful of recomputes, not 1000.

Everything here runs on the event loop's single thread: between "is it
running?" and "start it" there is no await, so no lock is needed.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Protocol

log = logging.getLogger("snare.collector")


class Rescorer(Protocol):
    async def recompute(self, session_key: str) -> object: ...


class ScoreScheduler:
    def __init__(self, store: Rescorer | None) -> None:
        self._store = store
        self._running: dict[str, asyncio.Task[None]] = {}
        self._again: set[str] = set()

    @property
    def enabled(self) -> bool:
        return self._store is not None

    def request(self, session_key: str | None) -> None:
        if self._store is None or not session_key:
            return
        if session_key in self._running:
            self._again.add(session_key)
            return
        self._running[session_key] = asyncio.create_task(self._run(session_key))

    async def _run(self, session_key: str) -> None:
        try:
            while True:
                self._again.discard(session_key)
                try:
                    await self._store.recompute(session_key)
                except Exception as error:  # a background task: nobody else would see it
                    # Type only: no session key, no data.
                    log.warning("session score not recomputed: %s", type(error).__name__)
                if session_key not in self._again:
                    return
        finally:
            self._running.pop(session_key, None)

    async def drain(self, timeout: float = 5.0) -> None:
        """At shutdown: let running recomputes finish (also the "again" runs), then cancel what's left."""
        deadline = asyncio.get_running_loop().time() + timeout
        while self._running:
            left = deadline - asyncio.get_running_loop().time()
            if left <= 0:
                break
            await asyncio.wait(list(self._running.values()), timeout=left)
        for task in list(self._running.values()):
            task.cancel()
        if self._running:
            await asyncio.gather(*self._running.values(), return_exceptions=True)
