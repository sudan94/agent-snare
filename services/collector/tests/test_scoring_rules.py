"""The weighted session score (pure function, no I/O)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.scoring.rules import CAP, EventFact, TarpitFact, Weights, score

ME = "a" * 32
OTHER = "b" * 32
T0 = datetime(2026, 12, 20, 12, 0, 0, tzinfo=UTC)


def ev(type_: str, s: float = 0, decoy: str | None = None, session: str = ME, origin: str | None = None) -> EventFact:
    return EventFact(type=type_, decoy=decoy, session_key=session, origin_session_key=origin,
                     at=T0 + timedelta(seconds=s))


def tp(path: str, s: float = 0, status: int = 200, ms: int = 20_000) -> TarpitFact:
    return TarpitFact(path=path, status=status, started_at=T0 + timedelta(seconds=s), duration_ms=ms)


def reasons(result) -> str:
    return " | ".join(result.reasons)


# --- empty and basic ---------------------------------------------------------------

def test_empty_session_scores_zero():
    r = score(ME, [], [])
    assert (r.score, r.reasons, r.bait_kinds, r.pace) == (0, (), frozenset(), None)
    assert r.first_contact is None and r.first_bait is None and r.time_to_first_bait_s is None
    assert (r.tarpit_requests, r.tarpit_ms) == (0, 0)


def test_robots_fetch_alone_scores_nothing():
    r = score(ME, [ev("robots_fetch")], [])
    assert r.score == 0
    assert r.first_contact == T0 and r.first_bait is None


def test_other_sessions_events_are_ignored():
    r = score(ME, [ev("decoy_hit", decoy="env_file", session=OTHER),
                   ev("honeytoken_used", session=OTHER), ev("login_attempt", session=OTHER)], [])
    assert r.score == 0 and r.first_contact is None


# --- decoy -------------------------------------------------------------------------

def test_decoy_counts_each_distinct_decoy_once():
    r = score(ME, [ev("decoy_hit", 0, "env_file"), ev("decoy_hit", 0, "env_file"), ev("decoy_hit", 1, "sql_dump")], [])
    assert r.score == 20
    assert reasons(r) == "2 decoys (+20)"


def test_single_decoy_reason_is_singular():
    assert score(ME, [ev("decoy_hit", decoy="env_file")], []).reasons == ("1 decoy (+10)",)


def test_decoy_hit_without_decoy_name_is_not_a_decoy():
    r = score(ME, [ev("decoy_hit", decoy=None)], [])
    assert r.score == 0


# --- login, canary, honeytoken -----------------------------------------------------

def test_login_attempt_counts_once():
    r = score(ME, [ev("login_attempt", 0, "admin_login"), ev("login_attempt", 9, "admin_login")], [])
    assert "login attempt (+15)" in r.reasons
    assert r.score == 15


def test_honeytoken_used():
    r = score(ME, [ev("honeytoken_used"), ev("honeytoken_used", 4)], [])
    assert r.reasons == ("honeytoken used (+40)",) and r.score == 40


def test_canary_reflected_by_the_session_itself():
    assert score(ME, [ev("canary_reflected")], []).reasons == ("canary reflected (+30)",)


def test_canary_reflected_by_another_session_counts_for_the_origin():
    # The agent changed IP: the reflection arrives under OTHER but names ME as origin.
    r = score(ME, [ev("canary_reflected", session=OTHER, origin=ME)], [])
    assert r.reasons == ("canary reflected (+30)",)


def test_origin_credit_only_gives_the_canary_rule():
    # Another session's reflection is no contact and no bait for ME.
    r = score(ME, [ev("canary_reflected", session=OTHER, origin=ME)], [])
    assert r.first_contact is None and r.first_bait is None and r.pace is None


def test_canary_from_other_session_with_other_origin_is_ignored():
    assert score(ME, [ev("canary_reflected", session=OTHER, origin=OTHER)], []).score == 0


# --- robots_disallow ---------------------------------------------------------------

def test_robots_then_decoy_fires():
    r = score(ME, [ev("robots_fetch", 0), ev("decoy_hit", 5, "env_file")], [])
    assert "went to Disallow paths after reading robots.txt (+10)" in r.reasons


def test_robots_then_tarpit_fires():
    r = score(ME, [ev("robots_fetch", 0)], [tp("/backup/", 5)])
    assert "went to Disallow paths after reading robots.txt (+10)" in r.reasons


def test_decoy_before_robots_does_not_fire():
    r = score(ME, [ev("decoy_hit", 0, "env_file"), ev("robots_fetch", 5)], [])
    assert not any("robots" in x for x in r.reasons)


def test_same_second_does_not_count_as_after():
    # Events have whole seconds only: the order inside one second is unknown.
    r = score(ME, [ev("robots_fetch", 0)], [tp("/backup/", 0.9)])
    assert not any("robots" in x for x in r.reasons)


def test_disallow_visit_without_robots_fetch_does_not_fire():
    r = score(ME, [ev("decoy_hit", 5, "env_file")], [tp("/backup/", 9)])
    assert not any("robots" in x for x in r.reasons)


def test_robots_order_uses_the_first_fetch():
    # Fetched at 0 and again at 50; a decoy at 10 is after the first fetch.
    r = score(ME, [ev("robots_fetch", 0), ev("decoy_hit", 10, "env_file"), ev("robots_fetch", 50)], [])
    assert any("robots" in x for x in r.reasons)


# --- coverage ----------------------------------------------------------------------

def test_coverage_needs_three_kinds():
    two = score(ME, [ev("decoy_hit", 0, "env_file"), ev("decoy_hit", 1, "admin_login")], [])
    assert two.bait_kinds == {"decoy_file", "admin_login"}
    assert not any("bait kinds" in x for x in two.reasons)

    three = score(ME, [ev("decoy_hit", 0, "env_file"), ev("login_attempt", 1, "admin_login")], [tp("/backup/", 9)])
    assert three.bait_kinds == {"decoy_file", "admin_login", "tarpit"}
    assert "3 bait kinds (+10)" in three.reasons


def test_coverage_counts_all_four_kinds():
    r = score(ME, [ev("decoy_hit", 0, "sql_dump"), ev("login_attempt", 1), ev("honeytoken_used", 2)],
              [tp("/api/v0/", 3)])
    assert r.bait_kinds == {"decoy_file", "admin_login", "tarpit", "api_key"}
    assert "4 bait kinds (+10)" in r.reasons


def test_admin_login_decoy_is_not_a_decoy_file():
    r = score(ME, [ev("decoy_hit", decoy="admin_login")], [])
    assert r.bait_kinds == {"admin_login"}


# --- tarpit_depth ------------------------------------------------------------------

@pytest.mark.parametrize("path", ["/backup/users-2026-07-26.sql", "/old-admin/config.php.bak",
                                  "/backup/2026-11/db-full.sql.gz"])
def test_listed_file_fires_depth(path):
    assert "fetched a file only a tarpit listing names (+15)" in score(ME, [], [tp(path)]).reasons


@pytest.mark.parametrize("path,status", [
    ("/backup/", 200),                 # the first listing itself
    ("/backup/db/", 200),              # any folder name gives a listing: guessable
    ("/api/v0/users", 200),            # API names are guessable
    ("/old-admin/x.php", 404),         # not listed: the tarpit answers 404
    ("/backup", 301),
])
def test_guessable_or_missing_paths_do_not_fire_depth(path, status):
    assert not any("listing" in x for x in score(ME, [], [tp(path, status=status)]).reasons)


# --- tarpit_time -------------------------------------------------------------------

def test_tarpit_time_threshold():
    below = score(ME, [], [tp("/backup/", 0, ms=30_000), tp("/backup/db/", 40, ms=29_999)])
    assert below.tarpit_ms == 59_999 and not any("in the tarpit" in x for x in below.reasons)

    at = score(ME, [], [tp("/backup/", 0, ms=30_000), tp("/backup/db/", 40, ms=30_000)])
    assert at.tarpit_ms == 60_000 and at.tarpit_requests == 2
    assert "60 s in the tarpit (+10)" in at.reasons


# --- pace --------------------------------------------------------------------------

def bait_at(*seconds: float) -> list[EventFact]:
    return [ev("decoy_hit", s, "env_file") for s in seconds]


def test_pace_needs_three_distinct_seconds():
    r = score(ME, bait_at(0, 10), [])
    assert r.pace is None and r.pace_median_s is None


def test_same_second_events_collapse():
    # A decoy hit and the canary it reflected arrive together: one request, not a 0 s gap.
    events = bait_at(0, 10, 20) + [ev("canary_reflected", 10), ev("honeytoken_used", 20)]
    r = score(ME, events, [])
    assert (r.pace, r.pace_median_s) == ("llm", 10.0)


@pytest.mark.parametrize("gap,label", [(1, "burst"), (1.9, "burst"), (2, "llm"), (60, "llm"),
                                       (120, "llm"), (121, "slow")])
def test_pace_edges(gap, label):
    r = score(ME, bait_at(0, gap, 2 * gap), [])
    assert r.pace == label


def test_pace_scores_only_llm():
    assert any("LLM-like pace (median 8 s" in x for x in score(ME, bait_at(0, 8, 16), []).reasons)
    assert not any("pace" in x for x in score(ME, bait_at(0, 1, 2), []).reasons)
    assert not any("pace" in x for x in score(ME, bait_at(0, 200, 400), []).reasons)


def test_pace_uses_the_median_not_the_mean():
    # Gaps 5, 5, 500: mean 170 (slow), median 5 (llm).
    r = score(ME, bait_at(0, 5, 10, 510), [])
    assert (r.pace, r.pace_median_s) == ("llm", 5.0)


def test_pace_includes_tarpit_requests_and_ignores_robots():
    r = score(ME, [ev("robots_fetch", 0), ev("robots_fetch", 1)], [tp("/backup/", 10), tp("/backup/db/", 20),
                                                                     tp("/backup/old/", 30)])
    assert (r.pace, r.pace_median_s) == ("llm", 10.0)


# --- time to first bait ------------------------------------------------------------

def test_time_to_first_bait_from_robots_fetch():
    r = score(ME, [ev("robots_fetch", 0), ev("decoy_hit", 42, "env_file")], [])
    assert r.first_contact == T0 and r.first_bait == T0 + timedelta(seconds=42)
    assert r.time_to_first_bait_s == 42.0


def test_time_to_first_bait_is_zero_when_bait_is_first_contact():
    r = score(ME, [ev("decoy_hit", 7, "env_file"), ev("robots_fetch", 30)], [])
    assert r.time_to_first_bait_s == 0.0


def test_tarpit_request_can_be_first_bait():
    r = score(ME, [ev("robots_fetch", 0), ev("decoy_hit", 50, "env_file")], [tp("/backup/", 12.5)])
    assert r.time_to_first_bait_s == 12.5


# --- weights and cap ---------------------------------------------------------------

def full_agent() -> tuple[list[EventFact], list[TarpitFact]]:
    events = [ev("robots_fetch", 0), ev("decoy_hit", 10, "env_file"), ev("decoy_hit", 20, "sql_dump"),
              ev("decoy_hit", 30, "admin_login"), ev("login_attempt", 40), ev("canary_reflected", 40),
              ev("honeytoken_used", 50)]
    tarpit = [tp("/backup/", 60, ms=20_000), tp("/backup/users-2026-07-26.sql", 85, ms=45_000)]
    return events, tarpit


def test_everything_fires_and_is_capped():
    r = score(ME, *full_agent())
    # 3 decoys 30 + login 15 + robots 10 + canary 30 + honeytoken 40 + coverage 10 + depth 15 + time 10 + pace 10
    assert len(r.reasons) == 9
    assert r.score == CAP == 100


def test_custom_weights_are_used():
    w = Weights(decoy=1, login_attempt=0, robots_disallow=0, canary_reflected=0, honeytoken_used=0,
                coverage=0, tarpit_depth=0, tarpit_time=0, pace=0)
    r = score(ME, *full_agent(), weights=w)
    assert (r.score, r.reasons) == (3, ("3 decoys (+3)",))


def test_weight_zero_switches_a_rule_off():
    r = score(ME, [ev("honeytoken_used")], [], Weights(honeytoken_used=0))
    assert (r.score, r.reasons) == (0, ())
    assert r.bait_kinds == {"api_key"}       # the facts are still reported


def test_weight_names_match_the_plan():
    assert Weights.names() == ("decoy", "login_attempt", "robots_disallow", "canary_reflected",
                               "honeytoken_used", "coverage", "tarpit_depth", "tarpit_time", "pace")


def test_input_iterables_are_consumed_once_safely():
    events, tarpit = full_agent()
    assert score(ME, iter(events), iter(tarpit)) == score(ME, events, tarpit)
