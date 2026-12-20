"""POST /v1/events end to end, with an in-memory store and a fixed clock."""

from __future__ import annotations

import json
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.settings import Settings
from app.signing import expected_signature
from app.store import MemoryEventStore
from tests.fakes import FakeSessions

SECRET = "intake-test-secret-0123456789"
NOW = 1797752212

EVENT = {
    "v": 1, "event_id": "0b6f2c1e-8a4d-4f7e-9c3b-2d5a6e7f8091", "type": "decoy_hit", "decoy": "config_backup",
    "method": "GET", "path": "/config.php.bak", "status": 200, "ip": "203.0.113.7",
    "user_agent": "Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent", "session_key": "5cb778ad636466c01b7cc404e9ab3abb",
    "login": None, "password_hmac": None, "canary": "kwbdv6tqniuj", "origin_session_key": None, "detail": None,
    "created_at": "2026-12-20T07:36:52Z",
}


@pytest.fixture
def store():
    return MemoryEventStore()


@pytest.fixture
def sessions():
    return FakeSessions()


@pytest.fixture
def client(store, sessions):
    return TestClient(create_app(Settings(secret=SECRET), store=store, sessions=sessions, clock=lambda: NOW))


def encode(event: dict) -> bytes:
    return json.dumps(event, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def post(client, body: bytes, ts: int = NOW, secret: str = SECRET, headers: dict | None = None):
    signed = {"X-Snare-Timestamp": str(ts), "X-Snare-Signature": expected_signature(secret, str(ts), body),
              "Content-Type": "application/json"}
    return client.post("/v1/events", content=body, headers=signed | (headers or {}))


def test_a_signed_event_is_stored(client, store):
    response = post(client, encode(EVENT))

    assert response.status_code == 202
    assert response.json() == {"status": "stored"}
    stored = store.events[UUID(EVENT["event_id"])]
    assert stored.model_dump(mode="json") == EVENT


def test_the_same_event_again_is_accepted_but_not_stored_twice(client, store):
    assert post(client, encode(EVENT)).status_code == 202

    again = post(client, encode(EVENT), ts=NOW + 5)   # a retry, freshly signed

    assert again.status_code == 200
    assert again.json() == {"status": "duplicate"}
    assert len(store.events) == 1


@pytest.mark.parametrize("change", [
    {"X-Snare-Signature": None},
    {"X-Snare-Timestamp": None},
    {"X-Snare-Signature": "v1=" + "0" * 64},
    {"X-Snare-Timestamp": str(NOW + 1)},   # header changed after signing
])
def test_unsigned_or_tampered_requests_get_401(client, store, change):
    body = encode(EVENT)
    headers = {"X-Snare-Timestamp": str(NOW), "X-Snare-Signature": expected_signature(SECRET, str(NOW), body)}
    for name, value in change.items():
        if value is None:
            headers.pop(name)
        else:
            headers[name] = value

    response = client.post("/v1/events", content=body, headers=headers)

    assert response.status_code == 401
    assert response.json() == {"error": "unauthorized"}
    assert store.events == {}


def test_other_secret_and_stale_time_get_401(client, store):
    assert post(client, encode(EVENT), secret="another-install-secret-000").status_code == 401
    assert post(client, encode(EVENT), ts=NOW - 301).status_code == 401
    assert post(client, encode(EVENT), ts=NOW + 301).status_code == 401
    assert store.events == {}


def test_the_body_is_not_parsed_before_the_signature_is_checked(client):
    # Broken JSON with a bad signature: 401, not 422. Nothing unsigned reaches the parser.
    response = client.post("/v1/events", content=b"{not json",
                           headers={"X-Snare-Timestamp": str(NOW), "X-Snare-Signature": "v1=" + "0" * 64})
    assert response.status_code == 401


@pytest.mark.parametrize("body, field", [
    (b"{not json", "body"),
    (encode({k: v for k, v in EVENT.items() if k != "detail"}), "detail"),       # missing key
    (encode(EVENT | {"extra": 1}), "extra"),                                        # unknown key
    (encode(EVENT | {"v": 2}), "v"),
    (encode(EVENT | {"status": "200"}), "status"),                                  # no coercion
    (encode(EVENT | {"status": 99}), "status"),
    (encode(EVENT | {"type": "something_else"}), "type"),
    (encode(EVENT | {"event_id": "not-a-uuid"}), "event_id"),
    (encode(EVENT | {"session_key": "XYZ"}), "session_key"),
    (encode(EVENT | {"canary": "housekeeping1"}), "canary"),
    (encode(EVENT | {"created_at": "2026-12-20 07:36:52"}), "created_at"),
    (encode(EVENT | {"created_at": "2026-12-20T07:36:52+00:00"}), "created_at"),
    (encode(EVENT | {"created_at": "2026-02-30T07:36:52Z"}), "created_at"),
    (encode(EVENT | {"path": "x" * 2049}), "path"),
])
def test_signed_but_invalid_events_get_422_with_field_names_only(client, store, body, field):
    response = post(client, body)

    assert response.status_code == 422
    answer = response.json()
    assert set(answer) == {"error", "fields"}   # nothing else: values are never echoed back
    assert answer["error"] == "invalid event"
    assert all(isinstance(f, str) and len(f) < 40 for f in answer["fields"])
    assert any(f == field or f.startswith(field) for f in answer["fields"]) or field == "body"
    assert store.events == {}


def test_too_large_bodies_get_413_before_anything_else(client, store):
    big = encode(EVENT | {"detail": "x" * 20_000})

    assert post(client, big).status_code == 413
    assert store.events == {}


def test_only_post(client):
    assert client.get("/v1/events").status_code == 405


def test_both_spec_vector_shapes_are_valid_events(client, store):
    # Vector B's body (quotes, U+00FC, nulls) parses as an event too.
    b = EVENT | {"event_id": "7d1e9f20-3c4b-4a5d-8e6f-9a0b1c2d3e4f", "type": "canary_reflected", "decoy": None,
                 "method": "POST", "path": "/login", "status": 419, "ip": "198.51.100.9",
                 "user_agent": 'Agent/1.0 "quoted" \u00fc', "session_key": "0123456789abcdef0123456789abcdef",
                 "canary": None, "detail": "site marker, in body", "created_at": "2026-12-20T07:37:30Z"}

    assert post(client, encode(b)).status_code == 202
    assert store.events[UUID(b["event_id"])].user_agent == 'Agent/1.0 "quoted" \u00fc'


def test_a_new_event_updates_its_session_once(client, sessions):
    post(client, encode(EVENT))
    post(client, encode(EVENT), ts=NOW + 5)   # Laravel's retry: duplicate

    assert [str(e.event_id) for e in sessions.recorded] == [EVENT["event_id"]]


def test_rejected_requests_never_touch_the_session(client, sessions):
    post(client, encode(EVENT), secret="another-install-secret-000")    # 401
    post(client, encode(EVENT | {"status": "200"}))                     # 422
    post(client, encode(EVENT | {"detail": "x" * 20_000}))              # 413

    assert sessions.recorded == []


def test_redis_down_after_storing_still_answers_202(store, caplog):
    client = TestClient(create_app(Settings(secret=SECRET), store=store, sessions=FakeSessions(fail=True),
                                   clock=lambda: NOW))

    with caplog.at_level("ERROR", logger="snare.collector"):
        response = post(client, encode(EVENT))

    assert response.status_code == 202          # no retry from Laravel
    assert UUID(EVENT["event_id"]) in store.events   # the event itself is safe
    assert EVENT["event_id"] in caplog.text and "session update failed" in caplog.text
    assert EVENT["ip"] not in caplog.text and EVENT["user_agent"] not in caplog.text


def test_other_errors_are_not_swallowed(store):
    # Only Redis errors are tolerated; a bug must still surface as a 500.
    client = TestClient(create_app(Settings(secret=SECRET), store=store, sessions=FakeSessions(fail=RuntimeError),
                                   clock=lambda: NOW), raise_server_exceptions=False)

    assert post(client, encode(EVENT)).status_code == 500
