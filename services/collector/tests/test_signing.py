"""signing.verify() against the test vectors in docs/collector-protocol.md.

Keep these identical to the spec (secret "test-secret"). The PHP side checks
the same vectors in packages/laravel-snare/tests/EventSignerTest.php.
"""

from __future__ import annotations

import pytest

from app.signing import expected_signature, verify

A_TS = "1797752212"
A_BODY = ('{"v":1,"event_id":"0b6f2c1e-8a4d-4f7e-9c3b-2d5a6e7f8091","type":"decoy_hit","decoy":"config_backup",'
          '"method":"GET","path":"/config.php.bak","status":200,"ip":"203.0.113.7",'
          '"user_agent":"Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent","session_key":"5cb778ad636466c01b7cc404e9ab3abb",'
          '"login":null,"password_hmac":null,"canary":"kwbdv6tqniuj","origin_session_key":null,"detail":null,'
          '"created_at":"2026-12-20T07:36:52Z"}').encode("utf-8")
A_SIG = "v1=d9d80f1b677484aa0e7b1434625531f983d435c7b3c73c1ec387972c2fa24076"

B_TS = "1797752250"
B_BODY = ('{"v":1,"event_id":"7d1e9f20-3c4b-4a5d-8e6f-9a0b1c2d3e4f","type":"canary_reflected","decoy":null,'
          '"method":"POST","path":"/login","status":419,"ip":"198.51.100.9","user_agent":"Agent/1.0 \\"quoted\\" \u00fc",'
          '"session_key":"0123456789abcdef0123456789abcdef","login":null,"password_hmac":null,"canary":null,'
          '"origin_session_key":null,"detail":"site marker, in body","created_at":"2026-12-20T07:37:30Z"}').encode("utf-8")
B_SIG = "v1=1598833bef2e3077da49979d1c809ccfc30ae1f5d9e8719727ee6963a7f89a4d"


def check(ts, sig, body, now=None, secret="test-secret"):
    return verify(secret, ts, sig, body, now=int(A_TS) if now is None else now, max_skew_seconds=300)


def test_vectors():
    import hashlib

    assert hashlib.sha256(A_BODY).hexdigest() == "d86c797e6b04a9278ac2927f44ca93c8a954c0d32c5b930eedfe49a42ebaa7ef"
    assert hashlib.sha256(B_BODY).hexdigest() == "90fc120299a0d3e50302d89d8f2b9ebedf14ded66fe78aae0c88dfb6cb77e4cd"
    assert expected_signature("test-secret", A_TS, A_BODY) == A_SIG
    assert expected_signature("test-secret", B_TS, B_BODY) == B_SIG
    assert check(A_TS, A_SIG, A_BODY)
    assert check(B_TS, B_SIG, B_BODY, now=int(B_TS))


@pytest.mark.parametrize("ts, sig, body, secret", [
    (A_TS, A_SIG, A_BODY.replace(b'"status":200', b'"status":201'), "test-secret"),  # body changed
    ("1797752213", A_SIG, A_BODY, "test-secret"),                                     # timestamp changed
    (A_TS, A_SIG, A_BODY, "other-secret"),                                            # other install
    (A_TS, B_SIG, A_BODY, "test-secret"),                                             # other event's signature
])
def test_any_change_is_rejected(ts, sig, body, secret):
    assert not check(ts, sig, body, secret=secret)


@pytest.mark.parametrize("ts, sig", [
    (None, A_SIG), (A_TS, None),
    ("+1797752212", A_SIG), ("01797752212", A_SIG), ("1797752212.0", A_SIG), (" 1797752212", A_SIG), ("", A_SIG),
    (A_TS, A_SIG.upper()), (A_TS, A_SIG[3:]), (A_TS, "v2=" + A_SIG[3:]), (A_TS, A_SIG + "00"), (A_TS, A_SIG + " "),
])
def test_malformed_headers_are_rejected(ts, sig):
    assert not check(ts, sig, A_BODY)


def test_timestamp_window_is_300_seconds_both_ways():
    t = int(A_TS)
    assert check(A_TS, A_SIG, A_BODY, now=t + 300)
    assert check(A_TS, A_SIG, A_BODY, now=t - 300)
    assert not check(A_TS, A_SIG, A_BODY, now=t + 301)   # replayed later
    assert not check(A_TS, A_SIG, A_BODY, now=t - 301)   # from the future
