"""FastAPI application.

Started with an app factory, so importing this module needs no settings:

    uvicorn --factory app.main:create_app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from contextlib import AsyncExitStack, asynccontextmanager

from fastapi import FastAPI
from redis.asyncio import Redis

from app.api import router
from app.sessions import SessionRecorder, SessionTracker
from app.settings import ConfigError, Settings
from app.store import EventStore
from app.store_pg import PostgresEventStore

# A hung Redis must not hang the intake: every Redis call gives up after this.
REDIS_TIMEOUT_SECONDS = 1.0


def create_app(
    settings: Settings | None = None,
    store: EventStore | None = None,
    sessions: SessionRecorder | None = None,
    clock: Callable[[], float] = time.time,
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
            if store is None:
                pg = await PostgresEventStore.connect(settings.database_url)
                stack.push_async_callback(pg.close)
                app.state.store = pg
            if sessions is None:
                redis = Redis.from_url(settings.redis_url, socket_timeout=REDIS_TIMEOUT_SECONDS,
                                       socket_connect_timeout=REDIS_TIMEOUT_SECONDS)
                stack.push_async_callback(redis.aclose)
                await redis.ping()  # from_url doesn't connect yet; fail at startup, not on the first event
                app.state.sessions = SessionTracker(redis, ttl_seconds=settings.session_ttl_seconds)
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
    app.include_router(router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        # Liveness only: answers without touching Postgres or Redis.
        return {"status": "ok"}

    return app
