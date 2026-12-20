"""Tarpit serving: pacing, the slow-slot cap, methods and routing. Sleep is injected: no test waits."""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from app.content.generator import Generator
from app.content.site import FakeSite
from app.main import create_app
from app.settings import ConfigError, Settings
from app.store import MemoryEventStore
from app.tarpit.pages import Tarpit
from app.tarpit.serve import MAX_ITEM_INTERVAL, TarpitServer
from tests.fakes import FakeSessions

SECRET = "tarpit-serve-secret-0123"
SITE = FakeSite(Generator(SECRET), "Harbor Parts Co.", None)
TARPIT = Tarpit(SITE)


class RecordingSleep:
    def __init__(self) -> None:
        self.calls: list[float] = []

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)


def app_client(sleep=None, **settings) -> tuple[TestClient, RecordingSleep]:
    sleep = sleep or RecordingSleep()
    settings = Settings(secret=SECRET, site_name="Harbor Parts Co.", **settings)
    app = create_app(settings, store=MemoryEventStore(), sessions=FakeSessions(), sleep=sleep)
    return TestClient(app), sleep


def collect(server: TarpitServer, page) -> list[bytes]:
    async def run() -> list[bytes]:
        return [chunk async for chunk in server.drip(page)]
    return asyncio.run(run())


# --- over HTTP -------------------------------------------------------------------------

@pytest.mark.parametrize("path, query", [
    ("/backup/", ""), ("/old-admin/users/", ""), ("/api/v0/users", "?cursor=0123456789abcdef"),
    ("/api/v0/keys", ""), ("/old-admin/phpinfo.php.txt", ""),
])
def test_the_served_bytes_are_the_page(path, query):
    client, _ = app_client()
    response = client.get(path + query)
    page = TARPIT.render(path, {"cursor": "0123456789abcdef"} if query else {})
    assert response.status_code == page.status
    assert response.content == page.data()
    assert response.headers["content-type"].split(";")[0] == page.content_type.split(";")[0]


def test_a_listing_drips_one_item_per_pause():
    client, sleep = app_client()
    page = TARPIT.render("/backup/")
    client.get("/backup/")
    assert len(sleep.calls) == len(page.items)
    assert sleep.calls == [min(MAX_ITEM_INTERVAL, 20.0 / len(page.items))] * len(page.items)
    assert sum(sleep.calls) <= 20.0


def test_a_big_file_drips_faster_but_ends_within_the_page_time():
    client, sleep = app_client()
    path = next("/backup/" + f for f in TARPIT.children("/backup/")[1] if f.endswith(".sql"))
    page = TARPIT.render(path)
    response = client.get(path)
    assert len(page.items) > 20
    assert response.content == page.data()
    assert response.headers["content-length"] == str(len(page.data()))
    assert response.headers["etag"] == page.headers["ETag"]
    assert sum(sleep.calls) == pytest.approx(20.0)


def test_archives_arrive_byte_for_byte():
    client, _ = app_client()
    path = next("/backup/" + f for f in TARPIT.children("/backup/")[1] if f.endswith((".gz", ".zip")))
    assert client.get(path).content == TARPIT.render(path).data()


@pytest.mark.parametrize("path", ["/api/v0/", "/api/v0/keys", "/backup", "/backup/../etc/", "/backupx",
                                  "/old-admin/passwords.txt", "/backup/%2e%2e/etc/"])
def test_pages_without_items_and_errors_are_sent_at_once(path):
    client, sleep = app_client()
    response = client.get(path, follow_redirects=False)
    assert sleep.calls == []
    assert response.status_code in (200, 301, 404)
    if path == "/backup":
        assert response.status_code == 301 and response.headers["location"] == "/backup/"
    if path.startswith(("/backup/..", "/backup/%2e")):
        assert response.status_code == 404


def test_zero_page_seconds_turns_the_drip_off():
    client, sleep = app_client(tarpit_page_seconds=0)
    assert client.get("/backup/").status_code == 200
    assert sleep.calls == []


@pytest.mark.parametrize("method", ["POST", "PUT", "DELETE", "PATCH", "OPTIONS"])
def test_other_methods_get_nginx_405(method):
    client, sleep = app_client()
    response = client.request(method, "/backup/")
    assert response.status_code == 405
    assert "nginx" in response.text and "detail" not in response.text
    assert sleep.calls == []


def test_head_is_answered_at_once_without_a_body():
    client, sleep = app_client()
    response = client.head("/backup/")
    assert response.status_code == 200 and response.content == b""
    assert sleep.calls == []


def test_the_intake_and_health_still_work_next_to_the_tarpit():
    client, _ = app_client()
    assert client.get("/health").json() == {"status": "ok"}
    assert client.post("/v1/events", content=b"{}").status_code == 401   # unsigned


def test_the_keys_endpoint_shows_the_same_key_as_laravel():
    client, _ = app_client(key_prefix="hpx_")
    key = client.get("/api/v0/keys").json()["data"][0]["key"]
    assert key == FakeSite(Generator(SECRET), "Harbor Parts Co.", "hpx_").internal_api_key()
    assert key.startswith("hpx_")


# --- the slow-slot cap ------------------------------------------------------------------

def test_above_the_cap_a_page_is_sent_at_once():
    sleep = RecordingSleep()
    server = TarpitServer(TARPIT, page_seconds=20, max_slow=1, sleep=sleep)
    page = TARPIT.render("/backup/")

    async def run() -> tuple[list[bytes], list[bytes], int]:
        first = server.drip(page)
        started = [await anext(first)]          # first client is reading: holds the only slot
        assert server.slow_now == 1
        second = [c async for c in server.drip(page)]
        assert sleep.calls == []                 # the second one didn't wait at all
        started += [c async for c in first]
        return started, second, server.slow_now

    first, second, after = asyncio.run(run())
    assert b"".join(first) == b"".join(second) == page.data()
    assert len(second) == 1 and after == 0


def test_a_disconnect_frees_the_slot():
    server = TarpitServer(TARPIT, page_seconds=20, max_slow=1, sleep=RecordingSleep())

    async def run() -> int:
        stream = server.drip(TARPIT.render("/backup/"))
        await anext(stream)
        await anext(stream)
        await stream.aclose()                    # what the server does when the client goes away
        return server.slow_now

    assert asyncio.run(run()) == 0


def test_a_cancelled_sleep_frees_the_slot():
    async def forever(_: float) -> None:
        await asyncio.Event().wait()

    server = TarpitServer(TARPIT, page_seconds=20, max_slow=5, sleep=forever)

    async def run() -> int:
        async def read() -> None:
            async for _ in server.drip(TARPIT.render("/backup/")):
                pass
        task = asyncio.create_task(read())
        await asyncio.sleep(0)
        await asyncio.sleep(0)
        assert server.slow_now == 1
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        return server.slow_now

    assert asyncio.run(run()) == 0


def test_a_generator_that_never_starts_takes_no_slot():
    server = TarpitServer(TARPIT, page_seconds=20, max_slow=1, sleep=RecordingSleep())
    server.drip(TARPIT.render("/backup/"))       # created but never read (client left before the first byte)
    assert server.slow_now == 0


def test_the_head_comes_before_the_first_pause():
    events: list[str] = []

    async def sleep(_: float) -> None:
        events.append("sleep")

    server = TarpitServer(TARPIT, page_seconds=20, max_slow=1, sleep=sleep)
    page = TARPIT.render("/backup/")

    async def run() -> None:
        async for chunk in server.drip(page):
            events.append(chunk.decode())

    asyncio.run(run())
    assert events[0] == page.head and events[1] == "sleep" and events[-1] == page.tail


# --- settings ---------------------------------------------------------------------------

def test_tarpit_settings_come_from_the_environment():
    s = Settings.from_env({"SNARE_SECRET": SECRET, "TARPIT_PAGE_SECONDS": "12.5", "TARPIT_MAX_SLOW": "7",
                           "SNARE_SITE_NAME": "Harbor Parts Co.", "SNARE_KEY_PREFIX": "hpx_"})
    assert (s.tarpit_page_seconds, s.tarpit_max_slow, s.site_name, s.key_prefix) == (12.5, 7, "Harbor Parts Co.", "hpx_")
    d = Settings.from_env({"SNARE_SECRET": SECRET})
    assert (d.tarpit_page_seconds, d.tarpit_max_slow, d.site_name, d.key_prefix) == (20.0, 100, None, None)


@pytest.mark.parametrize("name, value", [
    ("TARPIT_PAGE_SECONDS", "61"), ("TARPIT_PAGE_SECONDS", "-1"), ("TARPIT_PAGE_SECONDS", "nan"),
    ("TARPIT_PAGE_SECONDS", "inf"), ("TARPIT_PAGE_SECONDS", "soon"),
    ("TARPIT_MAX_SLOW", "-1"), ("TARPIT_MAX_SLOW", "10001"), ("TARPIT_MAX_SLOW", "1.5"),
])
def test_bad_tarpit_settings_stop_the_start(name, value):
    with pytest.raises(ConfigError, match=name):
        Settings.from_env({"SNARE_SECRET": SECRET, name: value})
