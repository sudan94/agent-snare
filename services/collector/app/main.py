"""FastAPI application.

Started with an app factory, so importing this module needs no settings:

    uvicorn --factory app.main:create_app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

from fastapi import FastAPI

from app.settings import Settings


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    # No /docs, /redoc or /openapi.json: this is an internal sidecar, and every
    # extra endpoint is surface. The protocol is documented in the repo.
    app = FastAPI(title="snare-collector", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings

    @app.get("/health")
    async def health() -> dict[str, str]:
        # Liveness only: answers without touching Postgres or Redis (added later).
        return {"status": "ok"}

    return app
