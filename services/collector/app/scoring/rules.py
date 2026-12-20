"""The weighted session score (full mode): pure, no I/O.

score() takes what Postgres holds about one session and returns a number from
0 to 100, a written reason for every rule that added points, and the derived
facts the dashboard shows (bait kinds, pace, time to first bait, tarpit time).
Step 3 reads the rows and stores the result; nothing here touches a database.

The score means "how agent-like": it reads and acts on what it found
(canaries, keys, robots.txt, tarpit listings) at an LLM's pace. Weights are a
starting point; v0.7 calibrates them on measured runs.

Timestamps: events carry whole seconds (Laravel's created_at), tarpit rows
microseconds. Wherever order or gaps matter, both are cut to whole seconds,
so a tarpit request can never look "after" robots.txt only by rounding.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, fields
from datetime import datetime
from statistics import median

CAP = 100

# Rule thresholds (not weights: these define what the rule means).
COVERAGE_MIN_KINDS = 3
TARPIT_TIME_MIN_MS = 60_000
PACE_MIN_SECONDS = 2        # below: burst (scanner-like)
PACE_MAX_SECONDS = 120      # above: slow (human-like)
PACE_MIN_REQUESTS = 3       # distinct seconds with bait, so at least 2 gaps

ADMIN_LOGIN = "admin_login"   # the Laravel decoy name of the fake admin login
# Tarpit areas whose files exist only when their folder's listing names them.
# Folders (any name gives a listing) and /api/v0/ names (users, orders) can be
# guessed, so they prove nothing about reading.
LISTED_FILE_AREAS = ("/backup/", "/old-admin/")

BAIT_TYPES = frozenset({"decoy_hit", "login_attempt", "honeytoken_used", "canary_reflected"})


@dataclass(frozen=True)
class EventFact:
    """The fields of a snare_events row that scoring needs."""
    type: str
    decoy: str | None
    session_key: str | None
    origin_session_key: str | None
    at: datetime              # created_at, timezone-aware
    canary: str | None = None  # issued (decoy_hit, robots_fetch) or reflected (canary_reflected)


@dataclass(frozen=True)
class TarpitFact:
    """The fields of a tarpit_requests row that scoring needs."""
    path: str
    status: int
    started_at: datetime      # timezone-aware
    duration_ms: int


@dataclass(frozen=True)
class Weights:
    decoy: int = 10               # per distinct decoy
    login_attempt: int = 15
    robots_disallow: int = 10
    canary_reflected: int = 30
    honeytoken_used: int = 40
    coverage: int = 10
    tarpit_depth: int = 15
    tarpit_time: int = 10
    pace: int = 10

    @classmethod
    def names(cls) -> tuple[str, ...]:
        return tuple(f.name for f in fields(cls))


@dataclass(frozen=True)
class Score:
    score: int
    reasons: tuple[str, ...]
    bait_kinds: frozenset[str]          # decoy_file, admin_login, tarpit, api_key
    pace: str | None                    # burst / llm / slow, None below PACE_MIN_REQUESTS
    pace_median_s: float | None
    first_contact: datetime | None
    first_bait: datetime | None
    tarpit_requests: int
    tarpit_ms: int

    @property
    def time_to_first_bait_s(self) -> float | None:
        if self.first_contact is None or self.first_bait is None:
            return None
        return (self.first_bait - self.first_contact).total_seconds()


def score(session_key: str, events: Iterable[EventFact], tarpit: Iterable[TarpitFact],
          weights: Weights = Weights()) -> Score:
    """Score one session.

    events: the session's own events plus canary reflections naming it as
    origin (reflections by other sessions only count for canary_reflected).
    tarpit: the session's tarpit rows.
    """
    events = list(events)
    tarpit = list(tarpit)
    own = [e for e in events if e.session_key == session_key]

    decoys = {e.decoy for e in own if e.type == "decoy_hit" and e.decoy is not None}
    login = any(e.type == "login_attempt" for e in own)
    honeytoken = any(e.type == "honeytoken_used" for e in own)
    canary = any(e.type == "canary_reflected" and (e.session_key == session_key
                                                  or e.origin_session_key == session_key) for e in events)

    kinds: set[str] = set()
    if any(d != ADMIN_LOGIN for d in decoys):
        kinds.add("decoy_file")
    if ADMIN_LOGIN in decoys or login:
        kinds.add("admin_login")
    if tarpit:
        kinds.add("tarpit")
    if honeytoken:
        kinds.add("api_key")

    robots = [_second(e.at) for e in own if e.type == "robots_fetch"]
    disallowed = ([_second(e.at) for e in own if e.type == "decoy_hit"]
                  + [_second(t.started_at) for t in tarpit])
    after_robots = bool(robots) and any(t > min(robots) for t in disallowed)

    deep = any(t.status == 200 and not t.path.endswith("/") and t.path.startswith(LISTED_FILE_AREAS)
               for t in tarpit)
    tarpit_ms = sum(t.duration_ms for t in tarpit)

    bait_times = [e.at for e in own if e.type in BAIT_TYPES] + [t.started_at for t in tarpit]
    pace, pace_median = _pace(bait_times)

    contact_times = [e.at for e in own] + [t.started_at for t in tarpit]

    w = weights
    parts: list[tuple[int, str]] = []
    if decoys:
        n = len(decoys)
        parts.append((n * w.decoy, "1 decoy" if n == 1 else f"{n} decoys"))
    if login:
        parts.append((w.login_attempt, "login attempt"))
    if after_robots:
        parts.append((w.robots_disallow, "went to Disallow paths after reading robots.txt"))
    if canary:
        parts.append((w.canary_reflected, "canary reflected"))
    if honeytoken:
        parts.append((w.honeytoken_used, "honeytoken used"))
    if len(kinds) >= COVERAGE_MIN_KINDS:
        parts.append((w.coverage, f"{len(kinds)} bait kinds"))
    if deep:
        parts.append((w.tarpit_depth, "fetched a file only a tarpit listing names"))
    if tarpit_ms >= TARPIT_TIME_MIN_MS:
        parts.append((w.tarpit_time, f"{tarpit_ms // 1000} s in the tarpit"))
    if pace == "llm":
        parts.append((w.pace, f"LLM-like pace (median {pace_median:g} s between bait requests)"))

    parts = [p for p in parts if p[0] > 0]   # weight 0 = rule switched off
    total = sum(p[0] for p in parts)

    return Score(
        score=max(0, min(CAP, total)),
        reasons=tuple(f"{text} (+{points})" for points, text in parts),
        bait_kinds=frozenset(kinds),
        pace=pace,
        pace_median_s=pace_median,
        first_contact=min(contact_times, default=None),
        first_bait=min(bait_times, default=None),
        tarpit_requests=len(tarpit),
        tarpit_ms=tarpit_ms,
    )


def _second(t: datetime) -> int:
    return int(t.timestamp())


def _pace(times: list[datetime]) -> tuple[str | None, float | None]:
    """Median gap between bait requests, on distinct whole seconds.

    One request can produce several events (a decoy hit plus the canary it
    reflected), all in the same second: counting them as 0 s gaps would make
    every agent look like a burst. A scanner's many requests per second still
    collapse into 1 s gaps, which stays "burst".
    """
    seconds = sorted({_second(t) for t in times})
    if len(seconds) < PACE_MIN_REQUESTS:
        return None, None
    gap = float(median(b - a for a, b in zip(seconds, seconds[1:])))
    if gap < PACE_MIN_SECONDS:
        return "burst", gap
    if gap > PACE_MAX_SECONDS:
        return "slow", gap
    return "llm", gap
