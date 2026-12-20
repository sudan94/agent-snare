"""Session key: groups requests of one visitor (docs/decoy-content-spec.md, "Session key").

Mirror of packages/laravel-snare/src/Support/SessionKey.php. Stored with every
event on both sides, so a tarpit request lands in the same session as the
visitor's decoy hits only if this matches exactly.
"""

from __future__ import annotations

import hashlib
import hmac


def session_key(secret: str, ip: str | None, user_agent: str | None) -> str:
    # PHP concatenates null as "": a missing IP or user agent is the empty string.
    message = f"snare/session\0{ip or ''}\0{user_agent or ''}".encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()[:32]
