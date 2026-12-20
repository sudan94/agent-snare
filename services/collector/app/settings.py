"""Collector settings, read from environment variables.

Plain Python instead of pydantic-settings (one dependency less). Values are
read once at startup; a missing or weak secret stops the service before it
accepts any request.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass

MIN_SECRET_LENGTH = 16


class ConfigError(RuntimeError):
    """A setting is missing or invalid. The message never contains secret values."""


@dataclass(frozen=True)
class Settings:
    # Shared with laravel-snare: verifies the HMAC on every event (docs/collector-protocol.md).
    secret: str
    # Allowed clock difference for X-Snare-Timestamp, in seconds (replay protection).
    max_skew_seconds: int = 300

    def __post_init__(self) -> None:
        if len(self.secret.strip()) < MIN_SECRET_LENGTH:
            raise ConfigError(f"SNARE_SECRET must be set and at least {MIN_SECRET_LENGTH} characters long.")
        if not 1 <= self.max_skew_seconds <= 3600:
            raise ConfigError("COLLECTOR_MAX_SKEW_SECONDS must be between 1 and 3600.")

    def __repr__(self) -> str:  # never print the secret, e.g. in tracebacks or logs
        return f"Settings(secret=<hidden>, max_skew_seconds={self.max_skew_seconds})"

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if environ is None else environ
        skew = env.get("COLLECTOR_MAX_SKEW_SECONDS", "300")
        try:
            skew_seconds = int(skew)
        except ValueError:
            raise ConfigError("COLLECTOR_MAX_SKEW_SECONDS must be a whole number.") from None
        return cls(secret=env.get("SNARE_SECRET", ""), max_skew_seconds=skew_seconds)
