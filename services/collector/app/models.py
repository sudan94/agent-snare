"""The event body, as docs/collector-protocol.md (v1) defines it.

Strict on purpose: every key must be present (null where empty), no extra
keys, no type coercion ("200" is not a status). Laravel always sends the
full shape, so anything else is a bug or a forgery and is rejected (422).
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

EventType = Literal["decoy_hit", "login_attempt", "robots_fetch", "honeytoken_used", "canary_reflected"]

SessionKey = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{32}$")]
_CREATED_AT = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


class Event(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)

    v: Literal[1]
    event_id: UUID
    type: EventType
    decoy: Annotated[str, StringConstraints(max_length=32)] | None
    method: Annotated[str, StringConstraints(min_length=1, max_length=10)]
    path: Annotated[str, StringConstraints(min_length=1, max_length=2048)]
    status: Annotated[int, Field(ge=100, le=599)]
    ip: Annotated[str, StringConstraints(max_length=45)] | None
    user_agent: Annotated[str, StringConstraints(max_length=1000)] | None
    session_key: SessionKey | None
    login: Annotated[str, StringConstraints(max_length=255)] | None
    password_hmac: Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{64}$")] | None
    canary: Annotated[str, StringConstraints(pattern=r"^[a-z2-7]{12}$")] | None
    origin_session_key: SessionKey | None
    detail: Annotated[str, StringConstraints(max_length=255)] | None
    created_at: datetime

    @field_validator("created_at", mode="before")
    @classmethod
    def _utc_string(cls, value: object) -> datetime:
        # Exactly the protocol's form; strict mode alone would also accept offsets.
        if not isinstance(value, str) or not _CREATED_AT.fullmatch(value):
            raise ValueError("created_at must look like 2026-12-20T07:36:52Z")
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
