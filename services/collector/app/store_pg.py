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


READER_ROLE = "snare_reader"
DASH_VIEWS = ("dash_visits", "dash_events", "dash_tarpit")


async def apply_schema(conn: asyncpg.Connection, reader_password: str | None = None) -> None:
    # Two collector processes starting at once would both run CREATE TABLE IF NOT EXISTS;
    # Postgres can then fail one of them with a duplicate-key error on its catalog.
    # A transaction-scoped advisory lock makes them take turns (also for CREATE ROLE).
    async with conn.transaction():
        await conn.execute("SELECT pg_advisory_xact_lock($1)", _SCHEMA_LOCK)
        await conn.execute(schema_sql())
        if reader_password is not None:
            await ensure_reader(conn, reader_password)


async def ensure_reader(conn: asyncpg.Connection, password: str) -> None:
    """Create or update the dashboard's login: SELECT on the dash_* views, nothing else.

    Runs at every startup, so a changed password takes effect on restart. Needs
    the collector's database user to be allowed to create roles (the lab's is).
    """
    await conn.execute(f"""
        DO $$ BEGIN
            IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{READER_ROLE}') THEN
                CREATE ROLE {READER_ROLE};
            END IF;
        END $$""")
    # ALTER ROLE takes no $1 parameters, so Postgres itself quotes the password
    # (format %L): no string building with the secret in Python. Not logged by the
    # server unless log_statement is set to 'ddl' or 'all' (default: 'none').
    alter = await conn.fetchval(
        f"SELECT format('ALTER ROLE {READER_ROLE} LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT "
        "NOREPLICATION CONNECTION LIMIT 5 PASSWORD %L', $1::text)", password)
    await conn.execute(alter)
    # A second guard behind the grants: transactions start read-only (the role could
    # SET it off in its own session, but has nothing it may write to), queries stay short.
    await conn.execute(f"ALTER ROLE {READER_ROLE} SET default_transaction_read_only = on")
    await conn.execute(f"ALTER ROLE {READER_ROLE} SET statement_timeout = '10s'")
    # Start from nothing on every table and view, then allow exactly the dashboard views.
    await conn.execute(f"REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {READER_ROLE}")
    await conn.execute(f"GRANT USAGE ON SCHEMA public TO {READER_ROLE}")
    await conn.execute(f"GRANT SELECT ON {', '.join(DASH_VIEWS)} TO {READER_ROLE}")


class PostgresEventStore:
    def __init__(self, pool: asyncpg.Pool) -> None:
        self._pool = pool

    @classmethod
    async def connect(cls, dsn: str, *, min_size: int = 1, max_size: int = 5,
                      reader_password: str | None = None) -> PostgresEventStore:
        pool = await asyncpg.create_pool(dsn, min_size=min_size, max_size=max_size)
        try:
            async with pool.acquire() as conn:
                await apply_schema(conn, reader_password)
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
