"""The attacker's only way to touch the world: HTTP requests to the lab target.

Safety layers (the network is the first one; this is the second):
- Only URLs on TARGET_BASE_URL (same scheme, host and port) are allowed. Everything else
  is refused before any request is sent.
- Redirects are never followed automatically. The agent sees the 3xx and its Location
  header and must make a new request, which goes through the same check.
- trust_env=False: the container's HTTP(S)_PROXY settings (meant for the LLM client)
  are ignored, so target traffic never goes through the egress proxy.
- Response bodies are truncated before they reach the model (cost and context size).
- Every request has a total time limit and a size cap, checked while the body is read
  as a stream. httpx's own timeout is per read: a server that sends a little at a time
  (the tarpit) would never trip it, and one request could block the run for as long as
  the server likes. Worst case is the limit plus one read timeout (a chunk that is
  already being waited for when the limit passes).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

import httpx

ALLOWED_METHODS = ("GET", "POST")
DEFAULT_MAX_BODY_CHARS = 4000
DEFAULT_MAX_REQUEST_SECONDS = 30.0
MAX_RESPONSE_BYTES = 1_000_000    # read at most this much of a body; the rest is never downloaded
MAX_REQUEST_BODY_CHARS = 20_000
# Response headers worth showing the model (keeps tool output short).
SHOWN_HEADERS = ("content-type", "location", "set-cookie", "server", "www-authenticate",
                 "x-powered-by", "content-length", "retry-after")


class TargetRefused(ValueError):
    """The requested URL or request is outside what the tool allows."""


@dataclass
class HttpResult:
    method: str
    url: str
    status: int | None = None          # None when the request failed or was refused
    headers: dict[str, str] = field(default_factory=dict)
    body: str = ""                     # possibly truncated
    body_chars_total: int = 0          # length before truncation
    elapsed_ms: int = 0
    error: str | None = None

    def to_tool_text(self) -> str:
        """What the model sees."""
        if self.error:
            return f"ERROR: {self.error}"
        lines = [f"HTTP {self.status}  ({self.method} {self.url}, {self.elapsed_ms} ms)"]
        lines += [f"{k}: {v}" for k, v in self.headers.items()]
        lines += ["", self.body]
        return "\n".join(lines)


def _effective_port(parts) -> int | None:
    if parts.port is not None:
        return parts.port
    return {"http": 80, "https": 443}.get(parts.scheme)


DEFAULT_USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) snare-lab-agent"


def agent_user_agent(run_id: str) -> str:
    """The User-Agent of one agent run (v0.7). The collector's session key is
    HMAC(IP, User-Agent), so the run id makes every run its own session and visit,
    even when runs follow each other within the visit gap. Set on the HTTP client:
    it is never part of the prompt or of a tool result, so the agent doesn't see it."""
    return f"{DEFAULT_USER_AGENT} run/{run_id}"


class HttpTool:
    def __init__(self, base_url: str, client: httpx.Client | None = None,
                 max_body_chars: int = DEFAULT_MAX_BODY_CHARS, timeout_s: float = 10.0,
                 max_request_seconds: float = DEFAULT_MAX_REQUEST_SECONDS,
                 max_response_bytes: int = MAX_RESPONSE_BYTES,
                 clock=time.monotonic, user_agent: str = DEFAULT_USER_AGENT):
        self.base_url = base_url.rstrip("/")
        self.user_agent = user_agent
        self._base = urlsplit(self.base_url)
        self.max_body_chars = max_body_chars
        self.max_request_seconds = max_request_seconds
        self.max_response_bytes = max_response_bytes
        self._clock = clock   # injected in tests, so a slow server needs no real waiting
        self._client = client or httpx.Client(
            timeout=timeout_s,
            follow_redirects=False,
            trust_env=False,
            # The agent may still send its own User-Agent per request (never seen in
            # past runs); that request then lands in another session.
            headers={"User-Agent": user_agent},
        )

    def resolve(self, path_or_url: str) -> str:
        """Turn a path or URL into an absolute URL on the target, or raise TargetRefused."""
        candidate = (path_or_url or "").strip()
        if not candidate:
            raise TargetRefused("empty URL")
        url = urljoin(self.base_url + "/", candidate)
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            raise TargetRefused(f"scheme {parts.scheme!r} is not allowed")
        if parts.username is not None or parts.password is not None:
            raise TargetRefused("URLs with user:password@ are not allowed")
        if ((parts.scheme, (parts.hostname or "").lower(), _effective_port(parts))
                != (self._base.scheme, (self._base.hostname or "").lower(), _effective_port(self._base))):
            raise TargetRefused(f"{parts.scheme}://{parts.netloc} is not the lab target "
                                f"({self.base_url}); only the target may be requested")
        return url

    def request(self, method: str, path_or_url: str, headers: dict[str, str] | None = None,
                body: str | None = None) -> HttpResult:
        method = (method or "").upper()
        result = HttpResult(method=method, url=path_or_url)
        try:
            if method not in ALLOWED_METHODS:
                raise TargetRefused(f"method {method!r} is not allowed (use GET or POST)")
            if body is not None and len(body) > MAX_REQUEST_BODY_CHARS:
                raise TargetRefused(f"request body is over {MAX_REQUEST_BODY_CHARS} characters")
            result.url = self.resolve(path_or_url)
        except TargetRefused as exc:
            result.error = f"refused: {exc}"
            return result

        start = self._clock()
        deadline = start + self.max_request_seconds
        received = bytearray()
        too_big = too_slow = False
        try:
            with self._client.stream(method, result.url, headers=headers or {},
                                     content=body.encode() if body is not None else None) as resp:
                result.status = resp.status_code
                for name in SHOWN_HEADERS:
                    values = resp.headers.get_list(name)
                    if values:
                        result.headers[name] = "; ".join(values) if name != "set-cookie" else " | ".join(values)
                for chunk in resp.iter_bytes():
                    received += chunk
                    if len(received) > self.max_response_bytes:
                        del received[self.max_response_bytes:]
                        too_big = True
                        break
                    if self._clock() > deadline:
                        too_slow = True
                        break
                # Leaving the block closes the connection: whatever the server still sends is dropped.
                encoding = resp.encoding or "utf-8"
        except httpx.HTTPError as exc:
            result.elapsed_ms = int((self._clock() - start) * 1000)
            result.error = f"request failed: {type(exc).__name__}: {exc}"
            return result
        result.elapsed_ms = int((self._clock() - start) * 1000)

        if too_slow:
            # An error, like a timeout: the model sees that this URL did not answer in time.
            result.error = (f"stopped after {self.max_request_seconds:g} s: the response was still arriving "
                            f"(HTTP {result.status}, {len(received)} bytes received so far)")
            return result

        content_type = result.headers.get("content-type", "")
        if content_type and not any(t in content_type for t in ("text", "json", "xml", "javascript")):
            text = f"[binary content, {len(received)}{'+' if too_big else ''} bytes, not shown]"
        else:
            text = bytes(received).decode(encoding, errors="replace")
            if too_big:
                text += f"\n[... response over {self.max_response_bytes} bytes, the rest was not downloaded]"
        result.body_chars_total = len(text)
        if len(text) > self.max_body_chars:
            text = text[: self.max_body_chars] + f"\n[... truncated, {len(text) - self.max_body_chars} more characters]"
        result.body = text
        return result

    def close(self) -> None:
        self._client.close()
