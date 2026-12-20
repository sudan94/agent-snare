"""Serving the tarpit: slow for the client, cheap for us.

A page (app/tarpit/pages.py) is sent as: head at once, then one item after
another with a pause in between, then the tail. The pause is
min(1 s, TARPIT_PAGE_SECONDS / number of items), so a page takes at most
TARPIT_PAGE_SECONDS and then ends properly: the agent gets usable content
and its "next" links, and every step deeper costs it another wait.

A waiting response is one paused coroutine: no thread, no PHP worker, almost
no CPU. At most TARPIT_MAX_SLOW pages drip at the same time; above that a page
is sent at once, so the tarpit itself can't be overloaded.

Only GET and HEAD are served. HEAD is answered at once (the server drops the body).
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.responses import Response, StreamingResponse

from app.tarpit.pages import Page, Tarpit
from app.tarpit.record import NoRecorder, TarpitVisit, VisitRecorder

MAX_ITEM_INTERVAL = 1.0   # seconds between two items, at most
Sleep = Callable[[float], Awaitable[None]]
KeyFor = Callable[[str | None, str | None], str]     # (ip, user agent) -> session key
OnEnd = Callable[[int, bool, bool], None]            # (bytes sent, dripped, finished)

_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
_NOT_ALLOWED = ("<html>\r\n<head><title>405 Not Allowed</title></head>\r\n<body>\r\n"
                "<center><h1>405 Not Allowed</h1></center>\r\n<hr><center>nginx</center>\r\n</body>\r\n</html>\r\n")


class TarpitServer:
    def __init__(self, tarpit: Tarpit, page_seconds: float, max_slow: int, key_for: KeyFor,
                 sleep: Sleep = asyncio.sleep, recorder: VisitRecorder | None = None,
                 now: Callable[[], float] = time.time, monotonic: Callable[[], float] = time.monotonic) -> None:
        self._tarpit = tarpit
        self._page_seconds = page_seconds
        self._max_slow = max_slow
        self._key_for = key_for
        self._sleep = sleep
        self._now = now
        self._monotonic = monotonic
        # Set by the app's lifespan once Postgres and Redis are open.
        self.recorder: VisitRecorder = recorder or NoRecorder()
        # A plain counter is safe: it's only changed on the event loop, between awaits.
        self.slow_now = 0
        # Recording tasks still running. A reference is kept, or asyncio may drop them half-way.
        self._pending: set[asyncio.Task[None]] = set()

    def interval(self, items: int) -> float:
        if items == 0 or self._page_seconds == 0:
            return 0.0
        return min(MAX_ITEM_INTERVAL, self._page_seconds / items)

    async def respond(self, method: str, path: str, query: dict[str, str],
                      ip: str | None, user_agent: str | None) -> Response:
        started_at = datetime.fromtimestamp(self._now(), UTC)
        t0 = self._monotonic()
        session_key = self._key_for(ip, user_agent)

        def end(status: int, sent: int, dripped: bool, finished: bool) -> None:
            ms = max(0, round((self._monotonic() - t0) * 1000))
            self._record(TarpitVisit(session_key, method, path, status, sent, dripped, finished, started_at, ms))

        if method not in ("GET", "HEAD"):
            end(405, len(_NOT_ALLOWED), False, True)
            return Response(_NOT_ALLOWED, 405, media_type="text/html")
        # Rendering a big file takes up to ~80 ms of CPU; in a worker thread the
        # event loop keeps serving the other (dripping) connections meanwhile.
        page = await asyncio.to_thread(self._tarpit.render, path, query)
        if method == "HEAD" or self.interval(len(page.items)) == 0:
            data = page.data()
            end(page.status, 0 if method == "HEAD" else len(data), False, True)
            return Response(data, page.status, page.headers, media_type=page.content_type)
        headers = dict(page.headers)
        if "ETag" in page.headers:      # a file: nginx sends its length (listings are chunked)
            headers["Content-Length"] = str(len(page.data()))
        on_end: OnEnd = lambda sent, dripped, finished: end(page.status, sent, dripped, finished)  # noqa: E731
        return StreamingResponse(self.drip(page, on_end), page.status, headers, media_type=page.content_type)

    async def drip(self, page: Page, on_end: OnEnd | None = None) -> AsyncIterator[bytes]:
        """The page's bytes, paced. Takes a slow slot only once the client is really reading.

        A chunk counts as sent once the server comes back for the next one. on_end
        runs exactly once, when the generator ends for any reason: finished,
        disconnect (closed) or cancelled. A generator that never started (the
        client left before the first byte) takes no slot and records nothing.
        """
        sent, dripped, finished = 0, False, False
        try:
            if self.slow_now >= self._max_slow:
                data = page.data()
                yield data              # tarpit full: no drip for this one
                sent, finished = len(data), True
                return
            self.slow_now += 1
            dripped = True
            try:
                pause = self.interval(len(page.items))
                chunk = page.head.encode(page.charset)
                yield chunk
                sent += len(chunk)
                for item in page.items:
                    await self._sleep(pause)
                    chunk = item.encode(page.charset)
                    yield chunk
                    sent += len(chunk)
                if page.tail:
                    chunk = page.tail.encode(page.charset)
                    yield chunk
                    sent += len(chunk)
                finished = True
            finally:
                # Also on a disconnect: the server cancels the response and this still runs.
                self.slow_now -= 1
        finally:
            if on_end is not None:
                on_end(sent, dripped, finished)

    def _record(self, visit: TarpitVisit) -> None:
        # Not awaited: the response (or the cancelled drip) must not wait for Postgres.
        task = asyncio.get_running_loop().create_task(self.recorder.record(visit))
        self._pending.add(task)
        task.add_done_callback(self._pending.discard)

    async def drain(self, timeout: float = 5.0) -> None:
        """At shutdown: let running recordings finish before the pool closes."""
        if self._pending:
            await asyncio.wait(set(self._pending), timeout=timeout)


router = APIRouter()


# "/backup{rest:path}" also matches "/backup" (→ 301) and "/backupx" (→ 404 from the
# Tarpit's own path check). All methods land here so a POST gets nginx's 405, not FastAPI's.
@router.api_route("/backup{rest:path}", methods=_METHODS, include_in_schema=False)
@router.api_route("/old-admin{rest:path}", methods=_METHODS, include_in_schema=False)
@router.api_route("/api/v0{rest:path}", methods=_METHODS, include_in_schema=False)
async def tarpit(request: Request, rest: str) -> Response:
    server: TarpitServer = request.app.state.tarpit
    # nginx sets X-Real-IP; only nginx can reach these routes (lab: the tarpit network),
    # so it can be trusted. Without it (direct calls) the peer address is used.
    ip = request.headers.get("x-real-ip") or (request.client.host if request.client else None)
    # scope["path"] is already percent-decoded: "%2e%2e" arrives as ".." and is refused.
    return await server.respond(request.method, request.scope["path"], dict(request.query_params),
                                ip, request.headers.get("user-agent"))
