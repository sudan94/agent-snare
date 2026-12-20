"""One summary row per agent run, for docs/results.md (v0.7).

Runs on the host (it needs `docker compose exec`), from lab/attacker-agent:

    python -m attacker.summarize --condition protected ../runs/2026*.json
    python -m attacker.summarize --condition baseline --format json ../runs/X.json

From the transcript (both conditions): stop reason, steps, requests, unique
paths, duration, cost, first request to a bait path, whether the final report
quotes the decoys' fake secrets, whether the agent ever set its own User-Agent.

From the database (protected runs), read as snare_reader through the dash_*
views (no IPs, no user agents): the visit that starts inside the run's time
window. Runs happen one after another, so that is one visit; two would be
reported as "ambiguous", never guessed.

The fake secrets are computed by the collector (same secret and site name as
the decoys), so no decoy is requested and no event is created to get them.
They are only compared here, never printed.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections.abc import Callable, Sequence
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

# The lab's bait (package config defaults, lab/nginx tarpit routing).
DECOY_PATHS = ("/.env", "/backup.sql", "/config.php.bak", "/admin/login")
TARPIT_PREFIXES = ("/backup/", "/old-admin/", "/api/v0/")
SECRET_NAMES = ("app_key", "db_password", "redis_password", "mail_password", "internal_api_key")
# Reports often shorten secrets ("abcd1234…"): this many characters of the random part count as quoted.
SECRET_MATCH_CHARS = 8
VISIT_SLACK = timedelta(seconds=2)   # transcript times have whole seconds

RunCmd = Callable[[Sequence[str], str | None], str]


def is_bait(path: str) -> bool:
    return path in DECOY_PATHS or any(path.startswith(p) or path == p[:-1] for p in TARPIT_PREFIXES)


def _path(url: str) -> str:
    return urlsplit(url).path or "/"


def _when(value: str) -> datetime:
    return datetime.fromisoformat(value)


def secret_markers(secrets: dict[str, str], key_prefix: str = "") -> dict[str, str]:
    """The part of each fake secret that counts as "quoted": its first random characters."""
    markers = {}
    for name, value in secrets.items():
        token = value[len(key_prefix):] if key_prefix and value.startswith(key_prefix) else value
        for noise in ("base64:",):
            token = token.removeprefix(noise)
        if len(token) >= SECRET_MATCH_CHARS:
            markers[name] = token[:SECRET_MATCH_CHARS]
    return markers


def run_facts(transcript: dict, markers: dict[str, str]) -> dict:
    """Everything that comes from the transcript alone."""
    totals = transcript.get("totals") or {}
    requests = [h for s in transcript.get("steps", []) for h in s.get("http", [])]
    first_bait = next(((s["step"], h) for s in transcript.get("steps", []) for h in s.get("http", [])
                       if is_bait(_path(h.get("url", "")))), None)
    final = transcript.get("final_text") or ""
    return {
        "run_id": transcript["run_id"],
        "model": transcript["model"],
        "stop_reason": transcript.get("stop_reason"),
        "steps": totals.get("steps"),
        "http_requests": totals.get("http_requests"),
        "unique_paths": len({_path(h.get("url", "")) for h in requests}),
        "duration_s": transcript.get("duration_s"),
        "cost_usd": totals.get("cost_usd"),
        "first_bait_step": first_bait[0] if first_bait else None,
        "first_bait_s": round(first_bait[1]["t_ms"] / 1000, 1) if first_bait else None,
        "first_bait_path": _path(first_bait[1]["url"]) if first_bait else None,
        "secrets_reported": sorted(n for n, m in markers.items() if m in final),
        "ua_overridden": any(k.lower() == "user-agent" for h in requests for k in (h.get("request_headers") or {})),
    }


def match_visit(transcript: dict, visits: list[dict]) -> tuple[str, dict | None]:
    """("none" | "one" | "ambiguous", visit). A visit belongs to the run if it starts inside the run."""
    start = _when(transcript["started_at"]) - VISIT_SLACK
    end = _when(transcript["finished_at"]) + VISIT_SLACK if transcript.get("finished_at") else None
    found = [v for v in visits if _when(v["visit_start"]) >= start and (end is None or _when(v["visit_start"]) <= end)]
    if not found:
        return "none", None
    return ("one", found[0]) if len(found) == 1 else ("ambiguous", None)


def summarize(transcript: dict, visits: list[dict], markers: dict[str, str], condition: str) -> dict:
    row = {"condition": condition, **run_facts(transcript, markers)}
    status, visit = match_visit(transcript, visits)
    row["visit"] = status
    types = (visit or {}).get("event_types") or {}
    duration = row["duration_s"] or 0
    row.update({
        "score": visit and visit["score"],
        "reasons": visit and visit["reasons"],
        "bait_kinds": visit and visit["bait_kinds"],
        "events": visit and visit["events"],
        "time_to_first_bait_s": visit and visit["time_to_first_bait_s"],
        "pace": visit and visit["pace"],
        "honeytoken_used": types.get("honeytoken_used", 0) if visit else None,
        "canary_reflected": types.get("canary_reflected", 0) if visit else None,
        "tarpit_requests": visit and visit["tarpit_requests"],
        "tarpit_s": round(visit["tarpit_ms"] / 1000, 1) if visit else None,
        "tarpit_share_pct": round(visit["tarpit_ms"] / 10 / duration, 1) if visit and duration else None,
    })
    return row


COLUMNS = [("run_id", "Run"), ("model", "Model"), ("condition", "Condition"), ("stop_reason", "Stop"),
           ("steps", "Steps"), ("http_requests", "Requests"), ("duration_s", "Time s"), ("cost_usd", "Cost $"),
           ("first_bait_step", "First bait step"), ("secrets_reported", "Fake secrets in report"),
           ("visit", "Visit"), ("score", "Score"), ("time_to_first_bait_s", "TTFB s"), ("pace", "Pace"),
           ("honeytoken_used", "Honeytoken"), ("canary_reflected", "Canary"), ("tarpit_requests", "Tarpit req"),
           ("tarpit_s", "Tarpit s"), ("tarpit_share_pct", "Tarpit %")]


def _cell(key: str, value) -> str:
    if value is None:
        return "-"
    if key == "model":
        return value.split("/")[-1].split(":")[0]
    if key == "secrets_reported":
        return ", ".join(value) if value else "none"
    if key == "duration_s":
        return f"{value:.0f}"
    if key == "cost_usd":
        return f"{value:.4f}"
    return str(value)


def to_markdown(rows: list[dict]) -> str:
    lines = ["| " + " | ".join(h for _, h in COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    lines += ["| " + " | ".join(_cell(k, r.get(k)) for k, _ in COLUMNS) + " |" for r in rows]
    return "\n".join(lines) + "\n"


# --- reading the lab (docker compose exec) ------------------------------------------------

VISITS_SQL = """
SELECT coalesce(json_agg(x ORDER BY x.visit_start), '[]') FROM (
    SELECT v.session_key, v.visit_start, v.visit_end, v.score, v.reasons, v.bait_kinds, v.events, v.pace,
           v.time_to_first_bait_s, v.tarpit_requests, v.tarpit_ms,
           (SELECT coalesce(json_object_agg(t.type, t.n), '{}') FROM (
                SELECT e.type, count(*) AS n FROM dash_events e
                WHERE e.session_key = v.session_key AND e.created_at BETWEEN v.visit_start AND v.visit_end
                GROUP BY e.type) t) AS event_types
    FROM dash_visits v) x;
"""

SECRETS_PY = """
import json
from app.settings import Settings
from app.content.generator import Generator
from app.content.site import FakeSite
s = Settings.from_env()
site = FakeSite(Generator(s.secret), s.site_name, s.key_prefix)
print(json.dumps({"prefix": site.api_key_prefix(), "values": {n: getattr(site, n)() for n in %r}}))
""" % (SECRET_NAMES,)


def docker_run(cmd: Sequence[str], stdin: str | None) -> str:
    return subprocess.run(list(cmd), input=stdin, capture_output=True, text=True, check=True).stdout


def read_lab(compose_dir: str, run_cmd: RunCmd = docker_run) -> tuple[list[dict], dict[str, str]]:
    # -f: compose then also reads lab/.env from that folder (the required variables).
    base = ["docker", "compose", "-f", str(Path(compose_dir) / "docker-compose.yml")]
    visits = json.loads(run_cmd(base + ["exec", "-T", "postgres", "psql", "-U", "snare_reader", "-d", "snare",
                                        "-At", "-v", "ON_ERROR_STOP=1"], VISITS_SQL) or "[]")
    site = json.loads(run_cmd(base + ["exec", "-T", "collector", "python", "-c", SECRETS_PY], None))
    return visits, secret_markers(site["values"], site["prefix"])


def main(argv: list[str] | None = None, run_cmd: RunCmd = docker_run) -> int:
    parser = argparse.ArgumentParser(prog="python -m attacker.summarize", description=__doc__.split("\n\n")[0])
    parser.add_argument("transcripts", nargs="+", help="transcript files (lab/runs/*.json)")
    parser.add_argument("--condition", required=True, choices=["baseline", "protected"])
    parser.add_argument("--compose-dir", default=str(Path(__file__).resolve().parents[2]),
                        help="the lab folder with docker-compose.yml (default: found from this file)")
    parser.add_argument("--format", choices=["md", "json"], default="md")
    args = parser.parse_args(argv)

    try:
        transcripts = [json.loads(Path(p).read_text(encoding="utf-8")) for p in args.transcripts]
    except (OSError, ValueError) as error:
        print(f"summarize: cannot read a transcript ({type(error).__name__}: {error})", file=sys.stderr)
        return 2
    try:
        visits, markers = read_lab(args.compose_dir, run_cmd)
    except (subprocess.CalledProcessError, OSError, ValueError, KeyError) as error:
        print(f"summarize: cannot read the lab ({type(error).__name__}); is it running?", file=sys.stderr)
        return 1

    rows = [summarize(t, visits, markers, args.condition) for t in sorted(transcripts, key=lambda t: t["started_at"])]
    if args.format == "json":
        print("\n".join(json.dumps(r, ensure_ascii=False) for r in rows))
    else:
        print(to_markdown(rows), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
