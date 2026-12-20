"""Skeleton: the app starts with valid settings and refuses to start without them."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import ConfigError, Settings
from app.store import MemoryEventStore
from tests.fakes import FakeSessions

SECRET = "test-secret-0123456789"
DB_PASSWORD = "db-pass-9f3k2"
DB_URL = f"postgresql://snare:{DB_PASSWORD}@postgres:5432/snare"


def client() -> TestClient:
    return TestClient(create_app(Settings(secret=SECRET), store=MemoryEventStore(), sessions=FakeSessions()))


def test_health_answers_ok():
    response = client().get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


@pytest.mark.parametrize("path", ["/docs", "/redoc", "/openapi.json"])
def test_no_api_docs_are_exposed(path):
    assert client().get(path).status_code == 404


def test_settings_come_from_the_environment():
    settings = Settings.from_env({"SNARE_SECRET": SECRET, "COLLECTOR_MAX_SKEW_SECONDS": "120"})

    assert settings.secret == SECRET
    assert settings.max_skew_seconds == 120
    assert settings.database_url is None
    assert Settings.from_env({"SNARE_SECRET": SECRET}).max_skew_seconds == 300
    assert Settings.from_env({"SNARE_SECRET": SECRET, "DATABASE_URL": DB_URL}).database_url == DB_URL
    assert Settings.from_env({"SNARE_SECRET": SECRET, "DATABASE_URL": ""}).database_url is None
    full = Settings.from_env({"SNARE_SECRET": SECRET, "REDIS_URL": "redis://redis:6379/0", "SESSION_TTL_SECONDS": "600"})
    assert (full.redis_url, full.session_ttl_seconds) == ("redis://redis:6379/0", 600)
    assert settings.session_ttl_seconds == 86400


@pytest.mark.parametrize("secret", ["", "   ", "short-secret"])
def test_missing_or_weak_secret_refuses_to_start(secret):
    with pytest.raises(ConfigError, match="SNARE_SECRET"):
        create_app(Settings.from_env({"SNARE_SECRET": secret}))


@pytest.mark.parametrize("skew", ["0", "-5", "86400", "five"])
def test_bad_skew_refuses_to_start(skew):
    with pytest.raises(ConfigError, match="COLLECTOR_MAX_SKEW_SECONDS"):
        Settings.from_env({"SNARE_SECRET": SECRET, "COLLECTOR_MAX_SKEW_SECONDS": skew})


def test_the_secret_never_shows_up_in_reprs_or_errors():
    assert SECRET not in repr(Settings(secret=SECRET))
    with pytest.raises(ConfigError) as error:
        Settings(secret="weak")
    assert "weak" not in str(error.value)


def test_without_a_database_url_the_app_refuses_to_start():
    # No silent fallback to an in-memory store.
    with pytest.raises(ConfigError, match="DATABASE_URL"):
        create_app(Settings.from_env({"SNARE_SECRET": SECRET, "REDIS_URL": "redis://redis"}))


def test_without_a_redis_url_the_app_refuses_to_start():
    with pytest.raises(ConfigError, match="REDIS_URL"):
        create_app(Settings.from_env({"SNARE_SECRET": SECRET, "DATABASE_URL": DB_URL}))


def test_creating_the_app_does_not_connect_yet():
    # Postgres and Redis open in the lifespan (when the server starts), not at import or factory time.
    app = create_app(Settings(secret=SECRET, database_url="postgresql://snare:x@unreachable.invalid/snare",
                              redis_url="redis://unreachable.invalid:6379/0"))
    assert not hasattr(app.state, "store")
    assert not hasattr(app.state, "sessions")


@pytest.mark.parametrize("url", ["http://redis:6379", "redis://", "redis://redis:port/0", "redis-host:6379"])
def test_an_invalid_redis_url_refuses_to_start(url):
    with pytest.raises(ConfigError, match="REDIS_URL"):
        Settings(secret=SECRET, redis_url=url)


@pytest.mark.parametrize("ttl", ["0", "59", "2592001", "a day"])
def test_bad_session_ttl_refuses_to_start(ttl):
    with pytest.raises(ConfigError, match="SESSION_TTL_SECONDS"):
        Settings.from_env({"SNARE_SECRET": SECRET, "SESSION_TTL_SECONDS": ttl})


def test_the_redis_password_never_shows_up_in_reprs():
    settings = Settings(secret=SECRET, redis_url="redis://:r3dis-pw@redis:6379/0")

    assert "r3dis-pw" not in repr(settings)
    assert settings.safe_redis_url == "redis://:***@redis:6379/0"


@pytest.mark.parametrize("url", [
    "mysql://snare:pw@db/snare",
    "postgres-db:5432",
    "postgresql:///snare",                 # no host
    f"postgresql://snare:{DB_PASSWORD}@postgres:notaport/snare",
])
def test_an_invalid_database_url_refuses_to_start_without_echoing_it(url):
    with pytest.raises(ConfigError, match="DATABASE_URL") as error:
        Settings(secret=SECRET, database_url=url)
    assert DB_PASSWORD not in str(error.value)
    assert url not in str(error.value)


def test_the_database_password_never_shows_up_in_reprs():
    settings = Settings(secret=SECRET, database_url=DB_URL)

    assert DB_PASSWORD not in repr(settings)
    assert settings.safe_database_url == "postgresql://snare:***@postgres:5432/snare"
    assert Settings(secret=SECRET, database_url="postgresql://postgres/snare").safe_database_url == (
        "postgresql://postgres/snare")
    # A password containing "@" is masked as a whole.
    assert "p@ss" not in repr(Settings(secret=SECRET, database_url="postgresql://u:p%40ss@db/x"))
    assert "p@ss" not in Settings(secret=SECRET, database_url="postgresql://u:p@ss@db/x").safe_database_url
