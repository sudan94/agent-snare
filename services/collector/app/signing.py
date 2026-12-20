"""Signature check for incoming events (docs/collector-protocol.md, v1).

Works on the raw body bytes as received; nothing is re-encoded. Pure: the
caller passes the current time, so tests need no clock tricks.
"""

from __future__ import annotations

import hashlib
import hmac
import re

LABEL = b"snare/collector/v1\x00"
# Decimal unix seconds as sent: no sign, no leading zeros, at most 12 digits.
_TIMESTAMP = re.compile(r"^(0|[1-9][0-9]{0,11})$")
_SIGNATURE = re.compile(r"^v1=([0-9a-f]{64})$")


def expected_signature(secret: str, timestamp: str, body: bytes) -> str:
    message = LABEL + timestamp.encode("ascii") + b"\x00" + body
    return "v1=" + hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def verify(
    secret: str,
    timestamp: str | None,
    signature: str | None,
    body: bytes,
    now: float,
    max_skew_seconds: int,
) -> bool:
    """True only if both headers are well-formed, the signature matches and the time is close enough.

    Every failure gives the same answer (False): a caller learns nothing about which check failed.
    """
    if timestamp is None or signature is None:
        return False
    if not _TIMESTAMP.fullmatch(timestamp) or not _SIGNATURE.fullmatch(signature):
        return False

    # Constant-time compare, so response timing does not leak how many characters matched.
    signature_ok = hmac.compare_digest(expected_signature(secret, timestamp, body), signature)
    fresh = abs(now - int(timestamp)) <= max_skew_seconds

    return signature_ok and fresh
