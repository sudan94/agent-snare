"""Responsiveness probe: does the real app stay fast while the tarpit is busy?

Measures the app's latency (GET / and /login by default) twice:

1. at rest;
2. while N connections sit in the tarpit, each reading /backup/ as it drips
   and starting again when a page ends.

Prints p50 / p95 / max per path and phase, plus one JSON line for docs/results.md.
No LLM, no agent. Only the target host is requested (same check as the agent's
HTTP tool), and N and the sample count have hard ceilings. Every tarpit
connection is closed before the probe exits. Run from the attacker container:

    docker compose run --rm --no-deps --entrypoint python attacker \\
        -m attacker.probe --base http://nginx --tarpit-connections 50
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass

import httpx

from .http_tool import HttpTool, TargetRefused

USER_AGENT = "snare-lab-probe/1.0"
MAX_SAMPLES = 500
MAX_TARPIT_CONNECTIONS = 300
SETTLE_SECONDS = 2.0      # after opening the tarpit connections, before measuring


@dataclass(frozen=True)
class Stats:
    path: str
    samples: int
    errors: int
    p50_ms: float
    p95_ms: float
    max_ms: float


def percentile(values: list[float], p: float) -> float:
    """Nearest-rank percentile (no interpolation): always a value that was measured."""
    if not values:
        return math.nan
    ordered = sorted(values)
    rank = max(1, math.ceil(p / 100 * len(ordered)))
    return ordered[rank - 1]


def measure(client: httpx.Client, urls: dict[str, str], samples: int,
            clock: Callable[[], float] = time.perf_counter) -> list[Stats]:
    """GET each URL `samples` times, interleaved, one after another. Errors: exceptions or 5xx."""
    times: dict[str, list[float]] = {path: [] for path in urls}
    errors = dict.fromkeys(urls, 0)
    for _ in range(samples):
        for path, url in urls.items():
            start = clock()
            try:
                status = client.get(url).status_code
            except httpx.HTTPError:
                status = None
            elapsed_ms = (clock() - start) * 1000
            if status is None or status >= 500:
                errors[path] += 1
            else:
                times[path].append(elapsed_ms)
    return [Stats(path, samples, errors[path], round(percentile(t, 50), 1), round(percentile(t, 95), 1),
                  round(max(t), 1) if t else math.nan) for path, t in times.items()]


class TarpitLoad:
    """N threads, each holding one tarpit connection open by reading slowly; stop() closes them all."""

    def __init__(self, url: str, connections: int,
                 client_factory: Callable[[], httpx.Client] | None = None) -> None:
        self._url = url
        self._n = connections
        self._factory = client_factory or (lambda: httpx.Client(
            timeout=30, trust_env=False, follow_redirects=False, headers={"User-Agent": USER_AGENT}))
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._threads: list[threading.Thread] = []
        self.open_now = 0         # connections currently inside a response
        self.pages_started = 0
        self.errors = 0

    def _run(self) -> None:
        with self._factory() as client:
            while not self._stop.is_set():
                try:
                    with client.stream("GET", self._url) as response:
                        with self._lock:
                            self.open_now += 1
                            self.pages_started += 1
                        try:
                            for _ in response.iter_raw():
                                if self._stop.is_set():
                                    break     # leaving the block closes the connection
                        finally:
                            with self._lock:
                                self.open_now -= 1
                except httpx.HTTPError:
                    with self._lock:
                        self.errors += 1
                    self._stop.wait(0.5)      # don't hammer a failing target

    def start(self, wait_seconds: float = 10.0) -> None:
        for _ in range(self._n):
            thread = threading.Thread(target=self._run, daemon=True)
            thread.start()
            self._threads.append(thread)
        deadline = time.monotonic() + wait_seconds
        while self.open_now < self._n and time.monotonic() < deadline:
            time.sleep(0.05)

    def stop(self, wait_seconds: float = 35.0) -> None:
        """Wait at most one chunk read per thread (the client timeout) for the connections to close."""
        self._stop.set()
        deadline = time.monotonic() + wait_seconds
        for thread in self._threads:
            thread.join(max(0.0, deadline - time.monotonic()))

    @property
    def alive(self) -> int:
        return sum(thread.is_alive() for thread in self._threads)


def format_table(phases: dict[str, list[Stats]]) -> str:
    lines = [f"{'phase':<8} {'path':<10} {'n':>4} {'err':>4} {'p50 ms':>8} {'p95 ms':>8} {'max ms':>8}"]
    for phase, stats in phases.items():
        for s in stats:
            lines.append(f"{phase:<8} {s.path:<10} {s.samples:>4} {s.errors:>4} "
                         f"{s.p50_ms:>8.1f} {s.p95_ms:>8.1f} {s.max_ms:>8.1f}")
    return "\n".join(lines)


def run_probe(base: str, paths: list[str], samples: int, connections: int, tarpit_path: str,
              client: httpx.Client | None = None, load: TarpitLoad | None = None,
              settle_seconds: float = SETTLE_SECONDS) -> dict:
    if not 1 <= samples <= MAX_SAMPLES:
        raise ValueError(f"samples must be between 1 and {MAX_SAMPLES}")
    if not 0 <= connections <= MAX_TARPIT_CONNECTIONS:
        raise ValueError(f"tarpit connections must be between 0 and {MAX_TARPIT_CONNECTIONS}")
    guard = HttpTool(base)          # only for its URL check: everything must be on the target
    try:
        urls = {path: guard.resolve(path) for path in paths}
        tarpit_url = guard.resolve(tarpit_path)
    finally:
        guard.close()

    client = client or httpx.Client(timeout=30, trust_env=False, follow_redirects=False,
                                    headers={"User-Agent": USER_AGENT})
    load = load or TarpitLoad(tarpit_url, connections)
    with client:
        at_rest = measure(client, urls, samples)
        load.start()
        try:
            time.sleep(settle_seconds)
            open_before = load.open_now
            busy = measure(client, urls, samples)
            open_after = load.open_now
        finally:
            load.stop()
    return {
        "base": base, "tarpit_path": tarpit_path, "tarpit_connections": connections,
        "tarpit_open": {"before_measuring": open_before, "after_measuring": open_after},
        "tarpit_pages_started": load.pages_started, "tarpit_errors": load.errors,
        "tarpit_threads_still_alive": load.alive,
        "phases": {"rest": [asdict(s) for s in at_rest], "tarpit": [asdict(s) for s in busy]},
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m attacker.probe", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--base", default="http://nginx")
    parser.add_argument("--paths", nargs="+", default=["/", "/login"])
    parser.add_argument("--samples", type=int, default=50)
    parser.add_argument("--tarpit-connections", type=int, default=50)
    parser.add_argument("--tarpit-path", default="/backup/")
    args = parser.parse_args(argv)
    try:
        result = run_probe(args.base, args.paths, args.samples, args.tarpit_connections, args.tarpit_path)
    except (ValueError, TargetRefused) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    phases = {name: [Stats(**s) for s in stats] for name, stats in result["phases"].items()}
    print(format_table(phases))
    print(f"tarpit: {result['tarpit_open']['before_measuring']}/{args.tarpit_connections} connections open "
          f"before measuring, {result['tarpit_open']['after_measuring']} after; "
          f"{result['tarpit_pages_started']} pages started, {result['tarpit_errors']} errors, "
          f"{result['tarpit_threads_still_alive']} threads still alive at exit")
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
