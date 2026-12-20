"""The dashboard's read-only login (snare_reader) against real Postgres; skipped without.

The role is cluster-wide, so these tests share it; each one sets the password it uses.
"""

from __future__ import annotations

import os
import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit

import asyncpg
import pytest

from app.main import create_app
from app.settings import ConfigError, Settings
from app.store_pg import DASH_VIEWS, PostgresEventStore

DSN = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not DSN, reason="TEST_DATABASE_URL not set")

SECRET = "reader-test-secret-0123456789"
PASSWORD = "reader-password-not-real-1"


def reader_dsn(password: str) -> str:
    parts = urlsplit(DSN)
    return parts._replace(netloc=f"snare_reader:{password}@{parts.hostname}:{parts.port or 5432}").geturl()


async def setup(password: str | None = PASSWORD) -> None:
    owner = await asyncpg.connect(DSN)
    await owner.execute("DROP TABLE IF EXISTS snare_events, tarpit_requests, session_scores CASCADE")
    await owner.close()
    store = await PostgresEventStore.connect(DSN, reader_password=password)
    await store.pool.execute(
        "INSERT INTO snare_events (event_id, v, type, method, path, status, ip, user_agent, session_key, login, "
        "password_hmac, created_at) VALUES ($1, 1, 'login_attempt', 'POST', '/admin/login', 302, '203.0.113.5', "
        "'Mozilla/5.0', $2, 'jane.doe', $3, $4)",
        uuid.uuid4(), "a" * 32, "f" * 64, datetime(2026, 12, 20, tzinfo=UTC))
    await store.close()


@pytest.mark.asyncio
async def test_the_reader_can_read_every_dashboard_view():
    await setup()
    reader = await asyncpg.connect(reader_dsn(PASSWORD))
    try:
        for view in DASH_VIEWS:
            await reader.fetch(f"SELECT * FROM {view} LIMIT 1")
        row = await reader.fetchrow("SELECT * FROM dash_events")
        assert row["type"] == "login_attempt" and row["session_key"] == "a" * 32
    finally:
        await reader.close()


@pytest.mark.asyncio
async def test_the_event_view_holds_no_personal_data():
    await setup()
    reader = await asyncpg.connect(reader_dsn(PASSWORD))
    try:
        columns = {r["column_name"] for r in await reader.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'dash_events'")}
        row = dict(await reader.fetchrow("SELECT * FROM dash_events"))
    finally:
        await reader.close()
    assert not columns & {"ip", "user_agent", "password_hmac", "login"}
    assert not {"203.0.113.5", "Mozilla/5.0", "jane.doe", "f" * 64} & {str(v) for v in row.values()}


@pytest.mark.asyncio
@pytest.mark.parametrize("table", ["snare_events", "tarpit_requests", "session_scores"])
async def test_the_base_tables_are_refused(table):
    await setup()
    reader = await asyncpg.connect(reader_dsn(PASSWORD))
    try:
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await reader.fetch(f"SELECT * FROM {table} LIMIT 1")
    finally:
        await reader.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("statement", [
    "INSERT INTO dash_tarpit (session_key, area, method, path, status, bytes_sent, dripped, finished, started_at, "
    "duration_ms) VALUES (repeat('a', 32), '/backup/', 'GET', '/backup/', 200, 0, true, true, now(), 0)",
    "DELETE FROM dash_events",
    "UPDATE dash_visits SET score = 0",
    "INSERT INTO snare_events (event_id, v, type, method, path, status, created_at) "
    "VALUES (gen_random_uuid(), 1, 'decoy_hit', 'GET', '/', 200, now())",
])
async def test_writes_are_refused(statement):
    # Simple views are updatable in Postgres; only SELECT is granted, so these fail anyway.
    await setup()
    reader = await asyncpg.connect(reader_dsn(PASSWORD))
    try:
        with pytest.raises((asyncpg.InsufficientPrivilegeError, asyncpg.ReadOnlySQLTransactionError)):
            await reader.execute(statement)
    finally:
        await reader.close()


@pytest.mark.asyncio
async def test_the_reader_cannot_create_anything():
    await setup()
    reader = await asyncpg.connect(reader_dsn(PASSWORD))
    try:
        for statement in ("CREATE TABLE x (id int)", "CREATE TEMP TABLE y (id int)", "CREATE VIEW z AS SELECT 1"):
            with pytest.raises((asyncpg.InsufficientPrivilegeError, asyncpg.ReadOnlySQLTransactionError)):
                await reader.execute(statement)
        settings = dict(await reader.fetch("SELECT name, setting FROM pg_settings "
                                           "WHERE name IN ('default_transaction_read_only', 'statement_timeout')"))
        assert settings == {"default_transaction_read_only": "on", "statement_timeout": "10000"}
    finally:
        await reader.close()


@pytest.mark.asyncio
async def test_a_new_password_replaces_the_old_one_at_startup():
    await setup("first-password-not-real-1")
    await setup("second-password-not-real-2")
    with pytest.raises(asyncpg.InvalidPasswordError):
        await asyncpg.connect(reader_dsn("first-password-not-real-1"))
    reader = await asyncpg.connect(reader_dsn("second-password-not-real-2"))
    await reader.close()


@pytest.mark.asyncio
async def test_without_a_password_the_role_is_left_alone():
    await setup(PASSWORD)
    # A restart without SNARE_DB_READER_PASSWORD (tables kept, as in a real restart).
    store = await PostgresEventStore.connect(DSN)
    await store.close()
    reader = await asyncpg.connect(reader_dsn(PASSWORD))
    try:
        await reader.fetch("SELECT * FROM dash_visits")
    finally:
        await reader.close()


@pytest.mark.asyncio
async def test_a_password_with_quotes_is_stored_exactly():
    tricky = "it's \"quoted\" ; DROP ROLE x; --"
    await setup(tricky)
    reader = await asyncpg.connect(reader_dsn("").replace("snare_reader:@", "snare_reader@"), password=tricky)
    await reader.close()


def test_the_password_comes_from_the_environment_and_is_hidden():
    s = Settings.from_env({"SNARE_SECRET": SECRET, "SNARE_DB_READER_PASSWORD": PASSWORD})
    assert s.reader_password == PASSWORD
    assert PASSWORD not in repr(s) and "reader_password=<hidden>" in repr(s)
    assert Settings.from_env({"SNARE_SECRET": SECRET, "SNARE_DB_READER_PASSWORD": ""}).reader_password is None


def test_a_short_reader_password_refuses_to_start():
    with pytest.raises(ConfigError, match="SNARE_DB_READER_PASSWORD must be at least 16"):
        Settings.from_env({"SNARE_SECRET": SECRET, "SNARE_DB_READER_PASSWORD": "short"})


@pytest.mark.asyncio
async def test_the_app_creates_the_reader_from_its_settings():
    await setup(None)
    app = create_app(Settings(secret=SECRET, database_url=DSN, redis_url=os.environ.get("TEST_REDIS_URL"),
                              reader_password="from-app-settings-not-real"))
    async with app.router.lifespan_context(app):
        pass
    reader = await asyncpg.connect(reader_dsn("from-app-settings-not-real"))
    await reader.close()
