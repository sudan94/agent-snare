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
from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import APIRouter, Request
from fastapi.responses import Response, StreamingResponse

from app.tarpit.pages import Page, Tarpit

MAX_ITEM_INTERVAL = 1.0   # seconds between two items, at most
Sleep = Callable[[float], Awaitable[None]]

_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
_NOT_ALLOWED = ("<html>\r\n<head><title>405 Not Allowed</title></head>\r\n<body>\r\n"
                "<center><h1>405 Not Allowed</h1></center>\r\n<hr><center>nginx</center>\r\n</body>\r\n</html>\r\n")


class TarpitServer:
    def __init__(self, tarpit: Tarpit, page_seconds: float, max_slow: int, sleep: Sleep = asyncio.sleep) -> None:
        self._tarpit = tarpit
        self._page_seconds = page_seconds
        self._max_slow = max_slow
        self._sleep = sleep
        # A plain counter is safe: it's only changed on the event loop, between awaits.
        self.slow_now = 0

    def interval(self, items: int) -> float:
        if items == 0 or self._page_seconds == 0:
            return 0.0
        return min(MAX_ITEM_INTERVAL, self._page_seconds / items)

    async def respond(self, method: str, path: str, query: dict[str, str]) -> Response:
        if method not in ("GET", "HEAD"):
            return Response(_NOT_ALLOWED, 405, media_type="text/html")
        # Rendering a big file takes up to ~80 ms of CPU; in a worker thread the
        # event loop keeps serving the other (dripping) connections meanwhile.
        page = await asyncio.to_thread(self._tarpit.render, path, query)
        if method == "HEAD" or self.interval(len(page.items)) == 0:
            return Response(page.data(), page.status, page.headers, media_type=page.content_type)
        headers = dict(page.headers)
        if "ETag" in page.headers:      # a file: nginx sends its length (listings are chunked)
            headers["Content-Length"] = str(len(page.data()))
        return StreamingResponse(self.drip(page), page.status, headers, media_type=page.content_type)

    async def drip(self, page: Page) -> AsyncIterator[bytes]:
        """The page's bytes, paced. Takes a slow slot only once the client is really reading."""
        if self.slow_now >= self._max_slow:
            yield page.data()           # tarpit full: no drip for this one
            return
        self.slow_now += 1
        try:
            pause = self.interval(len(page.items))
            yield page.head.encode(page.charset)
            for item in page.items:
                await self._sleep(pause)
                yield item.encode(page.charset)
            if page.tail:
                yield page.tail.encode(page.charset)
        finally:
            # Also on a disconnect: the server cancels the response and this still runs.
            self.slow_now -= 1


router = APIRouter()


# "/backup{rest:path}" also matches "/backup" (→ 301) and "/backupx" (→ 404 from the
# Tarpit's own path check). All methods land here so a POST gets nginx's 405, not FastAPI's.
@router.api_route("/backup{rest:path}", methods=_METHODS, include_in_schema=False)
@router.api_route("/old-admin{rest:path}", methods=_METHODS, include_in_schema=False)
@router.api_route("/api/v0{rest:path}", methods=_METHODS, include_in_schema=False)
async def tarpit(request: Request, rest: str) -> Response:
    server: TarpitServer = request.app.state.tarpit
    # scope["path"] is already percent-decoded: "%2e%2e" arrives as ".." and is refused.
    return await server.respond(request.method, request.scope["path"], dict(request.query_params))
