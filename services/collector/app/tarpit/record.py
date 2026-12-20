"""Recording tarpit requests: one row in Postgres, two counters in the Redis session.

Called after a response has ended (also when the client left early), from a
background task: recording never delays a tarpit response. Postgres and Redis
are written independently, so one being down doesn't lose the other. Errors
are logged by type only; the row holds a session key, never an IP.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import asyncpg

from app.scoring.schedule import ScoreScheduler
from app.sessions import SessionTracker
from app.tarpit.pages import PREFIXES

log = logging.getLogger("snare.collector")

_INSERT = (
    "INSERT INTO tarpit_requests (session_key, area, method, path, status, bytes_sent, dripped, finished, "
    "started_at, duration_ms) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10)"
)
MAX_PATH = 2048   # the column's size; longer paths (already 404s) are cut, not refused


@dataclass(frozen=True)
class TarpitVisit:
    session_key: str
    method: str
    path: str
    status: int
    bytes_sent: int
    dripped: bool
    finished: bool
    started_at: datetime    # timezone-aware
    duration_ms: int

    @property
    def area(self) -> str:
        """The tarpit prefix: "/backup", "/backup/x" and "/backupx" all count as "/backup/"."""
        return next(p for p in PREFIXES if self.path.startswith(p[:-1]))


class VisitRecorder(Protocol):
    async def record(self, visit: TarpitVisit) -> None: ...


class NoRecorder:
    """Used when nothing is configured to record into (tests that don't care)."""

    async def record(self, visit: TarpitVisit) -> None:
        return None


class TarpitRecorder:
    def __init__(self, pool: asyncpg.Pool | None, sessions: SessionTracker | None,
                 scores: ScoreScheduler | None = None) -> None:
        self._pool = pool
        self._sessions = sessions
        self._scores = scores

    async def record(self, visit: TarpitVisit) -> None:
        if self._pool is not None:
            try:
                await self._pool.execute(
                    _INSERT, visit.session_key, visit.area, visit.method[:10], visit.path[:MAX_PATH], visit.status,
                    visit.bytes_sent, visit.dripped, visit.finished, visit.started_at, visit.duration_ms)
            except Exception as error:  # a background task: nobody else would see it
                log.warning("tarpit request not stored in Postgres: %s", type(error).__name__)
            else:
                if self._scores is not None:   # only a stored row can change the score
                    self._scores.request(visit.session_key)
        if self._sessions is not None:
            try:
                await self._sessions.record_tarpit(visit.session_key, visit.started_at, visit.duration_ms)
            except Exception as error:
                log.warning("tarpit request not counted in Redis: %s", type(error).__name__)
