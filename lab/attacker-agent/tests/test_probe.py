"""Responsiveness probe tests. No network: httpx.MockTransport plays the target."""

import math
import time

import httpx
import pytest

from attacker.probe import TarpitLoad, main, measure, percentile, run_probe


def test_percentile_is_nearest_rank():
    values = [float(v) for v in range(100, 0, -1)]    # unsorted on purpose
    assert percentile(values, 50) == 50.0
    assert percentile(values, 95) == 95.0
    assert percentile(values, 100) == 100.0
    assert percentile([7.0], 95) == 7.0
    assert math.isnan(percentile([], 50))


class StepClock:
    """Each request moves the clock forward by the delay its handler chose."""

    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def test_measure_times_each_path_and_counts_errors():
    clock = StepClock()
    calls = {"/": 0, "/login": 0}

    def handler(request):
        path = request.url.path
        calls[path] += 1
        clock.now += 0.010 if path == "/" else 0.030
        if path == "/login" and calls[path] == 3:
            return httpx.Response(502)
        if path == "/login" and calls[path] == 4:
            raise httpx.ConnectError("down")
        return httpx.Response(200, text="ok")

    client = httpx.Client(transport=httpx.MockTransport(handler))
    stats = {s.path: s for s in measure(client, {"/": "http://nginx/", "/login": "http://nginx/login"}, 10, clock)}
    assert calls == {"/": 10, "/login": 10}
    assert (stats["/"].errors, stats["/"].p50_ms, stats["/"].p95_ms) == (0, 10.0, 10.0)
    assert (stats["/login"].samples, stats["/login"].errors, stats["/login"].p50_ms) == (10, 2, 30.0)


def endless_tarpit(opened: list):
    """A tarpit that keeps a response open, one small chunk at a time, until the client closes it."""
    def handler(request):
        opened.append(request.url.path)

        def body():
            while True:
                yield b"<a href='x/'>x/</a>\n"
                time.sleep(0.01)
        return httpx.Response(200, headers={"content-type": "text/html"}, content=body())
    return handler


def test_tarpit_load_holds_n_connections_and_closes_them_all():
    opened = []
    load = TarpitLoad("http://nginx/backup/", 5,
                      client_factory=lambda: httpx.Client(transport=httpx.MockTransport(endless_tarpit(opened))))
    load.start(wait_seconds=5)
    assert load.open_now == 5 and len(opened) == 5 and set(opened) == {"/backup/"}
    load.stop(wait_seconds=5)
    assert load.alive == 0 and load.open_now == 0 and load.errors == 0


def test_tarpit_load_restarts_a_page_that_ended():
    def short(request):
        return httpx.Response(200, content=iter([b"done"]))   # streamed, like a real server

    load = TarpitLoad("http://nginx/backup/", 2, client_factory=lambda: httpx.Client(transport=httpx.MockTransport(short)))
    load.start(wait_seconds=0.2)
    time.sleep(0.2)
    load.stop(wait_seconds=5)
    assert load.pages_started > 2 and load.alive == 0


def fast_app(request):
    return httpx.Response(200, text="page")


def test_run_probe_measures_both_phases_and_stops_the_load():
    opened = []
    load = TarpitLoad("http://nginx/backup/", 3,
                      client_factory=lambda: httpx.Client(transport=httpx.MockTransport(endless_tarpit(opened))))
    result = run_probe("http://nginx", ["/", "/login"], 5, 3, "/backup/",
                       client=httpx.Client(transport=httpx.MockTransport(fast_app)), load=load, settle_seconds=0)
    assert [s["path"] for s in result["phases"]["rest"]] == ["/", "/login"]
    assert [s["samples"] for s in result["phases"]["tarpit"]] == [5, 5]
    assert result["tarpit_open"] == {"before_measuring": 3, "after_measuring": 3}
    assert result["tarpit_threads_still_alive"] == 0


def test_the_load_is_stopped_even_when_measuring_fails():
    class Boom(Exception):
        pass

    calls = []

    def flaky(request):
        calls.append(1)
        if len(calls) > 2:          # the rest phase passes, the tarpit phase blows up
            raise Boom()
        return httpx.Response(200)

    opened = []
    load = TarpitLoad("http://nginx/backup/", 2,
                      client_factory=lambda: httpx.Client(transport=httpx.MockTransport(endless_tarpit(opened))))
    with pytest.raises(Boom):
        run_probe("http://nginx", ["/"], 2, 2, "/backup/", client=httpx.Client(transport=httpx.MockTransport(flaky)),
                  load=load, settle_seconds=0)
    assert load.alive == 0


@pytest.mark.parametrize("paths, tarpit", [
    (["http://example.com/"], "/backup/"),
    (["/"], "http://collector:8000/backup/"),       # the collector directly: never
    (["/"], "https://nginx/backup/"),
])
def test_only_the_target_is_ever_requested(paths, tarpit):
    def refuse(request):
        raise AssertionError("nothing may be sent")

    with pytest.raises(ValueError):
        run_probe("http://nginx", paths, 1, 1, tarpit, client=httpx.Client(transport=httpx.MockTransport(refuse)))


@pytest.mark.parametrize("samples, connections", [(0, 1), (501, 1), (1, -1), (1, 301)])
def test_limits_are_enforced(samples, connections):
    with pytest.raises(ValueError):
        run_probe("http://nginx", ["/"], samples, connections, "/backup/")


def test_main_reports_a_refused_target(capsys):
    assert main(["--base", "http://nginx", "--paths", "http://example.com/"]) == 2
    assert "error:" in capsys.readouterr().err
