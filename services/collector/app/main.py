"""FastAPI application.

Started with an app factory, so importing this module needs no settings:

    uvicorn --factory app.main:create_app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api import router
from app.settings import ConfigError, Settings
from app.store import EventStore
from app.store_pg import PostgresEventStore


def create_app(
    settings: Settings | None = None,
    store: EventStore | None = None,
    clock: Callable[[], float] = time.time,
) -> FastAPI:
    settings = settings or Settings.from_env()
    if store is None and settings.database_url is None:
        # No silent fallback to memory: events would vanish on every restart.
        raise ConfigError("DATABASE_URL must be set.")

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        if store is not None:  # injected (tests): its owner opens and closes it
            yield
            return
        # Runs once per worker process, before the first request. If Postgres is
        # unreachable, startup fails and uvicorn exits (compose restarts it).
        pg = await PostgresEventStore.connect(settings.database_url)
        app.state.store = pg
        try:
            yield
        finally:
            await pg.close()

    # No /docs, /redoc or /openapi.json: this is an internal sidecar, and every
    # extra endpoint is surface. The protocol is documented in the repo.
    app = FastAPI(title="snare-collector", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
    app.state.settings = settings
    # Set right away (not in the lifespan) so a TestClient used without `with` works too.
    if store is not None:
        app.state.store = store
    # Injected so tests can check the timestamp window without sleeping.
    app.state.clock = clock
    app.include_router(router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        # Liveness only: answers without touching Postgres or Redis.
        return {"status": "ok"}

    return app
