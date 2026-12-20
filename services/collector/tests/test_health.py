"""Skeleton: the app starts with valid settings and refuses to start without them."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import ConfigError, Settings

SECRET = "test-secret-0123456789"


def client() -> TestClient:
    return TestClient(create_app(Settings(secret=SECRET)))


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
    assert Settings.from_env({"SNARE_SECRET": SECRET}).max_skew_seconds == 300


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
