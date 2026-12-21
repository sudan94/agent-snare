"""FastAPI application.

Started with an app factory, so importing this module needs no settings:

    uvicorn --factory app.main:create_app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import UTC, datetime, timedelta

from fastapi import FastAPI
from redis.asyncio import Redis

from app.api import router
from app.retention import Retention
from app.content.generator import Generator
from app.content.session_key import session_key
from app.content.site import FakeSite
from app.scoring.schedule import ScoreScheduler
from app.scoring.store import ScoreStore
from app.sessions import SessionRecorder, SessionTracker
from app.settings import ConfigError, Settings
from app.store import EventStore
from app.store_pg import PostgresEventStore
from app.tarpit.pages import Tarpit
from app.tarpit.record import TarpitRecorder, VisitRecorder
from app.tarpit.serve import Sleep, TarpitServer
from app.tarpit.serve import router as tarpit_router

# A hung Redis must not hang the intake: every Redis call gives up after this.
REDIS_TIMEOUT_SECONDS = 1.0


def create_app(
    settings: Settings | None = None,
    store: EventStore | None = None,
    sessions: SessionRecorder | None = None,
    clock: Callable[[], float] = time.time,
    sleep: Sleep = asyncio.sleep,
    tarpit_recorder: VisitRecorder | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    # No silent fallback to memory: events and sessions would vanish on every restart.
    if store is None and settings.database_url is None:
        raise ConfigError("DATABASE_URL must be set.")
    if sessions is None and settings.redis_url is None:
        raise ConfigError("REDIS_URL must be set.")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # Runs once per worker process, before the first request. Opens only what
        # wasn't injected (tests own what they inject). If Postgres or Redis is
        # unreachable, startup fails and uvicorn exits (compose restarts it).
        # The exit stack closes whatever was opened, in reverse order, also when
        # a later step fails.
        async with AsyncExitStack() as stack:
            pool = tracker = None
            if store is None:
                pg = await PostgresEventStore.connect(settings.database_url, reader_password=settings.reader_password)
                stack.push_async_callback(pg.close)
                app.state.store = pg
                pool = pg.pool
            if sessions is None:
                redis = Redis.from_url(settings.redis_url, socket_timeout=REDIS_TIMEOUT_SECONDS,
                                       socket_connect_timeout=REDIS_TIMEOUT_SECONDS)
                stack.push_async_callback(redis.aclose)
                await redis.ping()  # from_url doesn't connect yet; fail at startup, not on the first event
                app.state.sessions = tracker = SessionTracker(redis, ttl_seconds=settings.session_ttl_seconds)
            if pool is not None:
                app.state.scores = ScoreScheduler(ScoreStore(
                    pool, settings.score_weights, timedelta(minutes=settings.visit_gap_minutes)))
                # Runs after the tarpit drain below (whose recordings still request scores), before the pool closes.
                stack.push_async_callback(app.state.scores.drain)
                # GDPR retention: once now, then hourly. Cancelled at shutdown before the pool closes.
                # Uses the app's clock, so tests with a fixed clock get a fixed cutoff too.
                retention = asyncio.create_task(Retention(
                    pool, settings.retention_days, now=lambda: datetime.fromtimestamp(clock(), UTC)).run_forever())
                stack.push_async_callback(_cancel, retention)
            if tarpit_recorder is None and (pool or tracker):
                app.state.tarpit.recorder = TarpitRecorder(pool, tracker, app.state.scores)
            # Pushed last, so it runs first at shutdown: recordings finish before pool and Redis close.
            stack.push_async_callback(app.state.tarpit.drain)
            yield

    # No /docs, /redoc or /openapi.json: this is an internal sidecar, and every
    # extra endpoint is surface. The protocol is documented in the repo.
    app = FastAPI(title="snare-collector", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.settings = settings
    # Injected ones are set right away (not in the lifespan) so a TestClient used without `with` works too.
    if store is not None:
        app.state.store = store
    if sessions is not None:
        app.state.sessions = sessions
    # Injected so tests can check the timestamp window without sleeping.
    app.state.clock = clock
    # Scoring needs Postgres: off (requests ignored) until the lifespan opens the pool.
    # An injected store is a test's own; it gets no scoring.
    app.state.scores = ScoreScheduler(None)
    app.include_router(router)

    # The tarpit (served to attackers through nginx). sleep is injected so tests don't wait.
    site = FakeSite(Generator(settings.secret), settings.site_name, settings.key_prefix)
    app.state.tarpit = TarpitServer(
        Tarpit(site), settings.tarpit_page_seconds, settings.tarpit_max_slow,
        key_for=lambda ip, user_agent: session_key(settings.secret, ip, user_agent),
        sleep=sleep, recorder=tarpit_recorder)
    app.include_router(tarpit_router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        # Liveness only: answers without touching Postgres or Redis.
        return {"status": "ok"}

    return app


async def _cancel(task: asyncio.Task[None]) -> None:
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass
