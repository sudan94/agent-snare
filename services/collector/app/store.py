"""Where accepted events go. The API only knows this interface; Step 4 adds
the Postgres implementation, tests use the in-memory one."""

from __future__ import annotations

from typing import Protocol
from uuid import UUID

from app.models import Event


class EventStore(Protocol):
    async def add(self, event: Event) -> bool:
        """Store the event. True if it was new, False if its event_id was already stored."""
        ...


class MemoryEventStore:
    """For tests and local trials only: forgets everything on restart."""

    def __init__(self) -> None:
        self.events: dict[UUID, Event] = {}

    async def add(self, event: Event) -> bool:
        if event.event_id in self.events:
            return False
        self.events[event.event_id] = event
        return True
