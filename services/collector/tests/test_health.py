"""Skeleton: the app starts with valid settings and refuses to start without them."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import ConfigError, Settings
from app.store import MemoryEventStore

SECRET = "test-secret-0123456789"
DB_PASSWORD = "db-pass-9f3k2"
DB_URL = f"postgresql://snare:{DB_PASSWORD}@postgres:5432/snare"


def client() -> TestClient:
    return TestClient(create_app(Settings(secret=SECRET), store=MemoryEventStore()))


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
        create_app(Settings.from_env({"SNARE_SECRET": SECRET}))


def test_creating_the_app_does_not_connect_yet():
    # The pool opens in the lifespan (when the server starts), not at import or factory time.
    app = create_app(Settings(secret=SECRET, database_url="postgresql://snare:x@unreachable.invalid/snare"))
    assert not hasattr(app.state, "store")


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
