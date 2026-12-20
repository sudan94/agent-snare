"""Splitting a session key's activity into visits (pure, no I/O)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from app.scoring.rules import EventFact, TarpitFact, score
from app.scoring.visits import split_visits

ME = "a" * 32
OTHER = "b" * 32
T0 = datetime(2026, 12, 20, 8, 0, 0, tzinfo=UTC)
GAP = timedelta(minutes=30)


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def ev(type_: str, m: float, session: str = ME, decoy: str | None = None,
       canary: str | None = None, origin: str | None = None) -> EventFact:
    return EventFact(type=type_, decoy=decoy, session_key=session, origin_session_key=origin, at=at(m), canary=canary)


def tp(m: float, path: str = "/backup/") -> TarpitFact:
    return TarpitFact(path=path, status=200, started_at=at(m), duration_ms=20_000)


def spans(visits) -> list[tuple[datetime, datetime]]:
    return [(v.start, v.end) for v in visits]


def test_no_activity_gives_no_visits():
    assert split_visits(ME, [], [], GAP) == []


def test_activity_within_the_gap_is_one_visit():
    visits = split_visits(ME, [ev("robots_fetch", 0), ev("decoy_hit", 29, decoy="env_file")], [tp(58)], GAP)
    assert spans(visits) == [(at(0), at(58))]
    assert len(visits[0].events) == 2 and len(visits[0].tarpit) == 1


def test_a_gap_of_exactly_the_limit_does_not_split():
    assert len(split_visits(ME, [ev("decoy_hit", 0), ev("decoy_hit", 30)], [], GAP)) == 1


def test_a_longer_gap_starts_a_new_visit():
    visits = split_visits(ME, [ev("decoy_hit", 0), ev("decoy_hit", 30.01)], [], GAP)
    assert spans(visits) == [(at(0), at(0)), (at(30.01), at(30.01))]


def test_lab_runs_hours_apart_are_separate_visits():
    # v0.4 run at 08:50, v0.5 run at 12:15, same session key.
    visits = split_visits(ME, [ev("robots_fetch", 50), ev("decoy_hit", 52), ev("robots_fetch", 255)],
                          [tp(257), tp(260)], GAP)
    assert spans(visits) == [(at(50), at(52)), (at(255), at(260))]
    assert [len(v.tarpit) for v in visits] == [0, 2]


def test_input_order_does_not_matter():
    events = [ev("decoy_hit", 100), ev("robots_fetch", 0), ev("decoy_hit", 10)]
    tarpit = [tp(105), tp(5)]
    a = split_visits(ME, events, tarpit, GAP)
    b = split_visits(ME, list(reversed(events)), list(reversed(tarpit)), GAP)
    assert spans(a) == spans(b) == [(at(0), at(10)), (at(100), at(105))]


def test_a_late_event_joins_two_visits():
    # Why the whole session is always split again: one late arrival bridges the gap.
    apart = [ev("decoy_hit", 0), ev("decoy_hit", 50)]
    assert len(split_visits(ME, apart, [], GAP)) == 2
    assert len(split_visits(ME, apart + [ev("decoy_hit", 25)], [], GAP)) == 1


def test_tarpit_requests_alone_make_visits():
    assert spans(split_visits(ME, [], [tp(0), tp(10), tp(100)], GAP)) == [(at(0), at(10)), (at(100), at(100))]


def test_other_sessions_events_are_dropped():
    visits = split_visits(ME, [ev("decoy_hit", 0), ev("decoy_hit", 5, session=OTHER),
                               ev("honeytoken_used", 6, session=OTHER)], [], GAP)
    assert len(visits) == 1 and [e.session_key for e in visits[0].events] == [ME]


def test_foreign_reflection_without_own_activity_gives_no_visits():
    assert split_visits(ME, [ev("canary_reflected", 0, session=OTHER, canary="c1", origin=ME)], [], GAP) == []


# --- canary credit for the origin session ------------------------------------------

def test_foreign_reflection_goes_to_the_visit_that_received_the_canary():
    events = [ev("decoy_hit", 0, decoy="admin_login", canary="c1"),          # visit 1 receives c1
              ev("decoy_hit", 120, decoy="env_file"),                         # visit 2
              ev("canary_reflected", 125, session=OTHER, canary="c1", origin=ME)]   # c1 comes back from a new IP
    visits = split_visits(ME, events, [], GAP)
    assert len(visits) == 2
    assert [e.type for e in visits[0].events] == ["decoy_hit", "canary_reflected"]
    assert [e.type for e in visits[1].events] == ["decoy_hit"]


def test_foreign_reflection_does_not_extend_or_open_a_visit():
    events = [ev("decoy_hit", 0, canary="c1"), ev("canary_reflected", 500, session=OTHER, canary="c1", origin=ME)]
    visits = split_visits(ME, events, [], GAP)
    assert spans(visits) == [(at(0), at(0))]


def test_canary_issued_by_robots_fetch_is_found_too():
    events = [ev("robots_fetch", 0, canary="r1"), ev("decoy_hit", 100),
              ev("canary_reflected", 101, session=OTHER, canary="r1", origin=ME)]
    visits = split_visits(ME, events, [], GAP)
    assert visits[0].events[-1].type == "canary_reflected"


def test_unknown_canary_goes_to_the_latest_visit_started_before_the_reflection():
    events = [ev("decoy_hit", 0), ev("decoy_hit", 100), ev("decoy_hit", 300),
              ev("canary_reflected", 150, session=OTHER, canary="zz", origin=ME)]
    visits = split_visits(ME, events, [], GAP)
    assert [len(v.events) for v in visits] == [1, 2, 1]


def test_reflection_before_any_visit_goes_to_the_first_visit():
    events = [ev("decoy_hit", 100), ev("canary_reflected", 0, session=OTHER, canary="zz", origin=ME)]
    assert [len(v.events) for v in split_visits(ME, events, [], GAP)] == [2]


def test_own_reflection_stays_in_its_own_visit():
    # The session itself sends c1 back a visit later: own activity, so the later visit.
    events = [ev("decoy_hit", 0, canary="c1"), ev("canary_reflected", 120, canary="c1", origin=ME)]
    visits = split_visits(ME, events, [], GAP)
    assert [[e.type for e in v.events] for v in visits] == [["decoy_hit"], ["canary_reflected"]]


def test_own_later_reflection_does_not_move_the_foreign_credit():
    # c1 is received in visit 1, sent back by the session itself in visit 2, and also from a new IP:
    # the new IP's reflection belongs to visit 1, where c1 was received, not to where it was echoed.
    events = [ev("decoy_hit", 0, canary="c1"), ev("canary_reflected", 120, canary="c1", origin=ME),
              ev("canary_reflected", 121, session=OTHER, canary="c1", origin=ME)]
    visits = split_visits(ME, events, [], GAP)
    assert [[e.session_key for e in v.events] for v in visits] == [[ME, OTHER], [ME]]


def test_reflection_naming_another_origin_is_dropped():
    events = [ev("decoy_hit", 0), ev("canary_reflected", 1, session=OTHER, canary="c1", origin=OTHER)]
    assert [len(v.events) for v in split_visits(ME, events, [], GAP)] == [1]


# --- together with score() ---------------------------------------------------------

def test_each_visit_scores_on_its_own():
    events = [ev("robots_fetch", 0), ev("decoy_hit", 1, decoy="env_file"),      # visit 1
              ev("honeytoken_used", 200)]                                       # visit 2
    first, second = (score(ME, v.events, v.tarpit) for v in split_visits(ME, events, [], GAP))
    assert first.reasons == ("1 decoy (+10)", "went to Disallow paths after reading robots.txt (+10)")
    assert second.reasons == ("honeytoken used (+40)",)
    assert first.time_to_first_bait_s == 60.0 and second.time_to_first_bait_s == 0.0


def test_credited_reflection_scores_in_the_origin_visit():
    events = [ev("decoy_hit", 0, decoy="admin_login", canary="c1"), ev("decoy_hit", 120, decoy="env_file"),
              ev("canary_reflected", 125, session=OTHER, canary="c1", origin=ME)]
    first, second = (score(ME, v.events, v.tarpit) for v in split_visits(ME, events, [], GAP))
    assert "canary reflected (+30)" in first.reasons
    assert "canary reflected (+30)" not in second.reasons
