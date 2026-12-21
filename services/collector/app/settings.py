"""Collector settings, read from environment variables.

Plain Python instead of pydantic-settings (one dependency less). Values are
read once at startup; a missing or weak secret stops the service before it
accepts any request.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from app.scoring.rules import Weights

MIN_SECRET_LENGTH = 16
MAX_SCORE_WEIGHT = 100     # one rule may fill the whole score, never more
MIN_RETENTION_DAYS = 1
MAX_RETENTION_DAYS = 3650


class ConfigError(RuntimeError):
    """A setting is missing or invalid. The message never contains secret values."""


@dataclass(frozen=True)
class Settings:
    # Shared with laravel-snare: verifies the HMAC on every event (docs/collector-protocol.md).
    secret: str
    # Allowed clock difference for X-Snare-Timestamp, in seconds (replay protection).
    max_skew_seconds: int = 300
    # postgresql://user:password@host:5432/db and redis://[:password@]host:6379/0.
    # Optional here so tests can inject their own store/tracker; create_app()
    # refuses to start without them when nothing is injected.
    database_url: str | None = None
    redis_url: str | None = None
    # How long a quiet session stays in Redis (renewed by every event).
    session_ttl_seconds: int = 24 * 3600
    # Tarpit pacing: a page is spread over at most this many seconds (0 = no drip),
    # and at most this many pages drip at the same time; the rest are sent at once.
    tarpit_page_seconds: float = 20.0
    tarpit_max_slow: int = 100
    # Must equal the Laravel app's APP_NAME and SNARE_KEY_PREFIX, or the tarpit shows
    # another fake company and an API key the Laravel middleware doesn't recognize.
    site_name: str | None = None
    key_prefix: str | None = None
    # Score weights per rule (SNARE_SCORE_<RULE>, 0 = rule off) and the quiet gap that
    # ends a visit: a session key's activity is scored per visit, not forever.
    score_weights: Weights = field(default_factory=Weights)
    visit_gap_minutes: int = 30
    # Password of the dashboard's read-only Postgres login (snare_reader). Unset: the
    # role is not created or changed.
    reader_password: str | None = None
    # GDPR: rows older than this are deleted (app/retention.py). Same variable name and
    # range as laravel-snare, so one value in the app's .env can serve both.
    retention_days: int = 30

    def __post_init__(self) -> None:
        if len(self.secret.strip()) < MIN_SECRET_LENGTH:
            raise ConfigError(f"SNARE_SECRET must be set and at least {MIN_SECRET_LENGTH} characters long.")
        if not 1 <= self.max_skew_seconds <= 3600:
            raise ConfigError("COLLECTOR_MAX_SKEW_SECONDS must be between 1 and 3600.")
        if not 60 <= self.session_ttl_seconds <= 30 * 24 * 3600:
            raise ConfigError("SESSION_TTL_SECONDS must be between 60 and 2592000 (30 days).")
        # Above 60 s a page would outlast typical client timeouts (the lab harness stops at 30 s).
        if not 0 <= self.tarpit_page_seconds <= 60:
            raise ConfigError("TARPIT_PAGE_SECONDS must be between 0 and 60.")
        if not 0 <= self.tarpit_max_slow <= 10_000:
            raise ConfigError("TARPIT_MAX_SLOW must be between 0 and 10000.")
        for name in Weights.names():
            if not 0 <= getattr(self.score_weights, name) <= MAX_SCORE_WEIGHT:
                raise ConfigError(f"{weight_env(name)} must be between 0 and {MAX_SCORE_WEIGHT}.")
        if self.reader_password is not None and len(self.reader_password) < MIN_SECRET_LENGTH:
            raise ConfigError(f"SNARE_DB_READER_PASSWORD must be at least {MIN_SECRET_LENGTH} characters long.")
        if not 1 <= self.visit_gap_minutes <= 24 * 60:
            raise ConfigError("SNARE_VISIT_GAP_MINUTES must be between 1 and 1440 (one day).")
        if not MIN_RETENTION_DAYS <= self.retention_days <= MAX_RETENTION_DAYS:
            raise ConfigError(f"SNARE_RETENTION_DAYS must be between {MIN_RETENTION_DAYS} and {MAX_RETENTION_DAYS}.")
        _check_url(self.database_url, ("postgresql", "postgres"),
                   "DATABASE_URL must look like postgresql://user:password@host:5432/dbname.")
        _check_url(self.redis_url, ("redis", "rediss"),
                   "REDIS_URL must look like redis://host:6379/0 (or rediss:// for TLS).")

    def __repr__(self) -> str:  # never print the secret or a password, e.g. in tracebacks or logs
        return (f"Settings(secret=<hidden>, max_skew_seconds={self.max_skew_seconds}, "
                f"database_url={self.safe_database_url}, redis_url={self.safe_redis_url}, "
                f"session_ttl_seconds={self.session_ttl_seconds}, tarpit_page_seconds={self.tarpit_page_seconds}, "
                f"tarpit_max_slow={self.tarpit_max_slow}, site_name={self.site_name!r}, key_prefix={self.key_prefix!r}, "
                f"score_weights={self.score_weights}, visit_gap_minutes={self.visit_gap_minutes}, "
                f"reader_password={'<hidden>' if self.reader_password else None}, "
                f"retention_days={self.retention_days})")

    @property
    def safe_database_url(self) -> str | None:
        """The URL with the password replaced, for logs."""
        return _mask(self.database_url)

    @property
    def safe_redis_url(self) -> str | None:
        return _mask(self.redis_url)

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if environ is None else environ
        return cls(
            secret=env.get("SNARE_SECRET", ""),
            max_skew_seconds=_int(env, "COLLECTOR_MAX_SKEW_SECONDS", 300),
            database_url=env.get("DATABASE_URL") or None,
            redis_url=env.get("REDIS_URL") or None,
            session_ttl_seconds=_int(env, "SESSION_TTL_SECONDS", 24 * 3600),
            tarpit_page_seconds=_float(env, "TARPIT_PAGE_SECONDS", 20.0),
            tarpit_max_slow=_int(env, "TARPIT_MAX_SLOW", 100),
            site_name=env.get("SNARE_SITE_NAME") or None,
            key_prefix=env.get("SNARE_KEY_PREFIX") or None,
            score_weights=Weights(**{name: _int(env, weight_env(name), getattr(Weights(), name))
                                     for name in Weights.names()}),
            visit_gap_minutes=_int(env, "SNARE_VISIT_GAP_MINUTES", 30),
            reader_password=env.get("SNARE_DB_READER_PASSWORD") or None,
            retention_days=_int(env, "SNARE_RETENTION_DAYS", 30),
        )


def weight_env(rule: str) -> str:
    """The environment variable of a rule's weight, e.g. SNARE_SCORE_HONEYTOKEN_USED."""
    return "SNARE_SCORE_" + rule.upper()


def _int(env: Mapping[str, str], name: str, default: int) -> int:
    try:
        return int(env.get(name, str(default)))
    except ValueError:
        raise ConfigError(f"{name} must be a whole number.") from None


def _float(env: Mapping[str, str], name: str, default: float) -> float:
    # "nan" and "inf" parse, but then fail the range check in Settings.
    try:
        return float(env.get(name, str(default)))
    except ValueError:
        raise ConfigError(f"{name} must be a number.") from None


def _check_url(url: str | None, schemes: tuple[str, ...], message: str) -> None:
    if url is None:
        return
    try:
        parts = urlsplit(url)
        parts.port  # urlsplit checks the port only when it is read
        valid = parts.scheme in schemes and bool(parts.hostname)
    except ValueError:  # e.g. "postgres:notaport"
        valid = False
    if not valid:
        # The URL itself is not echoed: it usually contains a password.
        raise ConfigError(message)


def _mask(url: str | None) -> str | None:
    if url is None:
        return None
    parts = urlsplit(url)
    if parts.password is None:
        return url
    host = parts.netloc.rsplit("@", 1)[1]
    return parts._replace(netloc=f"{parts.username or ''}:***@{host}").geturl()
