"""FastAPI application.

Started with an app factory, so importing this module needs no settings:

    uvicorn --factory app.main:create_app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import time
from collections.abc import Callable

from fastapi import FastAPI

from app.api import router
from app.settings import Settings
from app.store import EventStore, MemoryEventStore


def create_app(
    settings: Settings | None = None,
    store: EventStore | None = None,
    clock: Callable[[], float] = time.time,
) -> FastAPI:
    settings = settings or Settings.from_env()

    # No /docs, /redoc or /openapi.json: this is an internal sidecar, and every
    # extra endpoint is surface. The protocol is documented in the repo.
    app = FastAPI(title="snare-collector", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    # Step 4 replaces the default with Postgres; until then events live in memory.
    app.state.store = store or MemoryEventStore()
    # Injected so tests can check the timestamp window without sleeping.
    app.state.clock = clock
    app.include_router(router)

    @app.get("/health")
    async def health() -> dict[str, str]:
        # Liveness only: answers without touching Postgres or Redis (added later).
        return {"status": "ok"}

    return app
