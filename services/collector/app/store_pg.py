"""Postgres event store (asyncpg, no ORM).

    store = await PostgresEventStore.connect("postgresql://user:pass@host/db")
    await store.add(event)   # True = new, False = event_id already stored
    await store.close()
"""

from __future__ import annotations

from importlib.resources import files

import asyncpg

from app.models import Event

COLUMNS = (
    "event_id", "v", "type", "decoy", "method", "path", "status", "ip", "user_agent", "session_key",
    "login", "password_hmac", "canary", "origin_session_key", "detail", "created_at",
)

# Built once from COLUMNS so the column list and the $n placeholders can't drift apart.
_INSERT = (
    f"INSERT INTO snare_events ({', '.join(COLUMNS)}) "
    f"VALUES ({', '.join(f'${i}' for i in range(1, len(COLUMNS) + 1))}) "
    "ON CONFLICT (event_id) DO NOTHING "
    "RETURNING event_id"
)

# Any fixed number works; it only has to be the same for every collector process.
_SCHEMA_LOCK = 0x736E617265  # "snare"


def schema_sql() -> str:
    return files("app").joinpath("schema.sql").read_text(encoding="utf-8")


async def apply_schema(conn: asyncpg.Connection) -> None:
    # Two collector processes starting at once would both run CREATE TABLE IF NOT EXISTS;
    # Postgres can then fail one of them with a duplicate-key error on its catalog.
    # A transaction-scoped advisory lock makes them take turns.
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock($1)", _SCHEMA_LOCK)
        await conn.execute(schema_sql())


class PostgresEventStore:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    @classmethod
    async def connect(cls, dsn: str, *, min_size: int = 1, max_size: int = 5) -> PostgresEventStore:
        pool = await asyncpg.create_pool(dsn, min_size=min_size, max_size=max_size)
        try:
            async with pool.acquire() as conn:
                await apply_schema(conn)
        except BaseException:
            await pool.close()
            raise
        return cls(pool)

    @property
    def pool(self) -> asyncpg.Pool:
        """Shared with the tarpit recorder: one pool per process, not two."""
        return self._pool

    async def close(self) -> None:
        await self._pool.close()

    async def add(self, event: Event) -> bool:
        values = [getattr(event, name) for name in COLUMNS]
        # RETURNING gives a row only when the insert happened, so one round trip
        # answers "new or duplicate" without a race between a SELECT and an INSERT.
        inserted = await self._pool.fetchval(_INSERT, *values)
        return inserted is not None
