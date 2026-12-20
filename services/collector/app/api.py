"""POST /v1/events: the signed intake (docs/collector-protocol.md).

Order of checks matters: size, then signature, then parsing. An unsigned or
forged request is rejected before its body is parsed at all.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from redis.exceptions import RedisError

from app.models import Event
from app.signing import verify

# One event is well under 8 KB (path 2048 + user agent 1000 + small fields).
MAX_BODY_BYTES = 16 * 1024

router = APIRouter()
log = logging.getLogger("snare.collector")


@router.post("/v1/events")
async def receive_event(request: Request) -> JSONResponse:
    state = request.app.state

    declared = request.headers.get("content-length")
    if declared is not None and (not declared.isdigit() or int(declared) > MAX_BODY_BYTES):
        return JSONResponse({"error": "body too large"}, status_code=413)
    body = await request.body()
    if len(body) > MAX_BODY_BYTES:
        return JSONResponse({"error": "body too large"}, status_code=413)

    if not verify(
        state.settings.secret,
        request.headers.get("x-snare-timestamp"),
        request.headers.get("x-snare-signature"),
        body,
        now=state.clock(),
        max_skew_seconds=state.settings.max_skew_seconds,
    ):
        # Deliberately vague: no hint whether the signature, the format or the time was wrong.
        return JSONResponse({"error": "unauthorized"}, status_code=401)

    try:
        event = Event.model_validate_json(body)
    except ValidationError as error:
        # Only the field names, never the values (they may hold personal data).
        fields = sorted({".".join(str(p) for p in e["loc"]) or "body" for e in error.errors()})
        return JSONResponse({"error": "invalid event", "fields": fields}, status_code=422)

    if not await state.store.add(event):
        # Already stored and already counted: a retry must not count twice.
        return JSONResponse({"status": "duplicate"}, status_code=200)

    try:
        await state.sessions.record(event)
    except RedisError:
        # The event is safe in Postgres. Answering with an error would make Laravel
        # retry, the retry would be a duplicate, and the session would never be
        # counted anyway. So: log it (no personal data, just the id) and accept.
        log.exception("session update failed for event %s", event.event_id)

    # Background recompute (v0.6): never waits, never fails the intake. A reflected
    # canary also changes the score of the session that received it.
    state.scores.request(event.session_key)
    if event.type == "canary_reflected" and event.origin_session_key != event.session_key:
        state.scores.request(event.origin_session_key)
    return JSONResponse({"status": "stored"}, status_code=202)
