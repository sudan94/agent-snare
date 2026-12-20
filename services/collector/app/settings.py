"""Collector settings, read from environment variables.

Plain Python instead of pydantic-settings (one dependency less). Values are
read once at startup; a missing or weak secret stops the service before it
accepts any request.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass
from urllib.parse import urlsplit

MIN_SECRET_LENGTH = 16


class ConfigError(RuntimeError):
    """A setting is missing or invalid. The message never contains secret values."""


@dataclass(frozen=True)
class Settings:
    # Shared with laravel-snare: verifies the HMAC on every event (docs/collector-protocol.md).
    secret: str
    # Allowed clock difference for X-Snare-Timestamp, in seconds (replay protection).
    max_skew_seconds: int = 300
    # postgresql://user:password@host:5432/db. Optional here so tests can inject a store;
    # create_app() refuses to start without it when no store is injected.
    database_url: str | None = None

    def __post_init__(self) -> None:
        if len(self.secret.strip()) < MIN_SECRET_LENGTH:
            raise ConfigError(f"SNARE_SECRET must be set and at least {MIN_SECRET_LENGTH} characters long.")
        if not 1 <= self.max_skew_seconds <= 3600:
            raise ConfigError("COLLECTOR_MAX_SKEW_SECONDS must be between 1 and 3600.")
        if self.database_url is not None:
            try:
                parts = urlsplit(self.database_url)
                parts.port  # urlsplit checks the port only when it is read
                valid = parts.scheme in ("postgresql", "postgres") and bool(parts.hostname)
            except ValueError:  # e.g. "postgres:notaport"
                valid = False
            if not valid:
                # The URL itself is not echoed: it usually contains the password.
                raise ConfigError("DATABASE_URL must look like postgresql://user:password@host:5432/dbname.")

    def __repr__(self) -> str:  # never print the secret or the DB password, e.g. in tracebacks or logs
        return (f"Settings(secret=<hidden>, max_skew_seconds={self.max_skew_seconds}, "
                f"database_url={self.safe_database_url})")

    @property
    def safe_database_url(self) -> str | None:
        """The URL with the password replaced, for logs."""
        if self.database_url is None:
            return None
        parts = urlsplit(self.database_url)
        if parts.password is None:
            return self.database_url
        netloc = parts.netloc.rsplit("@", 1)[1]
        return parts._replace(netloc=f"{parts.username}:***@{netloc}").geturl()

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if environ is None else environ
        skew = env.get("COLLECTOR_MAX_SKEW_SECONDS", "300")
        try:
            skew_seconds = int(skew)
        except ValueError:
            raise ConfigError("COLLECTOR_MAX_SKEW_SECONDS must be a whole number.") from None
        return cls(
            secret=env.get("SNARE_SECRET", ""),
            max_skew_seconds=skew_seconds,
            database_url=env.get("DATABASE_URL") or None,
        )
