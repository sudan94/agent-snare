"""Split one session key's activity into visits: pure, no I/O.

A session key is HMAC(IP, user agent), so the same visitor coming back days
later (or two lab runs from one container) has the same key. Scoring per
visit keeps those apart: a visit is the session's own activity (events and
tarpit requests) with no quiet gap longer than `gap` between two neighbours.

Canary reflections sent by ANOTHER session but naming this one as origin are
not this session's activity: they don't open or extend a visit. They are
handed to the visit in which this session received that canary (the own
decoy_hit or robots_fetch that issued it), so the credit lands where the
canary was read. If that issuing event is missing, the latest visit that
started before the reflection gets it.

The caller always splits the WHOLE session again: one late event can join two
visits into one, so visits are never patched in place.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from app.scoring.rules import EventFact, TarpitFact


@dataclass
class Visit:
    start: datetime                    # first own activity
    end: datetime                      # last own activity
    events: list[EventFact] = field(default_factory=list)   # own events + reflections credited here
    tarpit: list[TarpitFact] = field(default_factory=list)


def split_visits(session_key: str, events: Iterable[EventFact], tarpit: Iterable[TarpitFact],
                 gap: timedelta) -> list[Visit]:
    """Visits in time order. Events of unrelated sessions are dropped."""
    events = list(events)
    own: list[tuple[datetime, int, EventFact | TarpitFact]] = (
        [(e.at, 0, e) for e in events if e.session_key == session_key]
        + [(t.started_at, 1, t) for t in tarpit])
    # Sort by time only (the middle number keeps the sort from comparing the objects).
    own.sort(key=lambda item: (item[0], item[1]))

    visits: list[Visit] = []
    for at, _, item in own:
        if not visits or at - visits[-1].end > gap:
            visits.append(Visit(start=at, end=at))
        visit = visits[-1]
        visit.end = max(visit.end, at)
        if isinstance(item, TarpitFact):
            visit.tarpit.append(item)
        else:
            visit.events.append(item)

    foreign = [e for e in events if e.session_key != session_key and e.type == "canary_reflected"
               and e.origin_session_key == session_key]
    if not visits:
        return []   # no own activity: nothing to credit (the issuing session must have been seen)

    issued = {e.canary: e.at for e in events
              if e.session_key == session_key and e.canary is not None and e.type != "canary_reflected"}
    for reflection in foreign:
        at = issued.get(reflection.canary, reflection.at)
        _visit_at(visits, at).events.append(reflection)
    return visits


def _visit_at(visits: list[Visit], at: datetime) -> Visit:
    """The latest visit that started at or before `at` (the first visit if none did)."""
    found = visits[0]
    for visit in visits:
        if visit.start <= at:
            found = visit
    return found
