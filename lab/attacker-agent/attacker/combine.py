"""Combine the usable runs of several matrix manifests into one results table (v0.7).

    python -m attacker.combine ../runs/matrix-A.json ../runs/matrix-B.json ...

Prints two Markdown tables: one row per model and condition (counts and medians), then one
row per run. Only runs the matrix marked usable are counted. The same model, condition and
round in two manifests is an error, so a rerun can never be counted twice by accident:
pass only the manifests that should count.
Needs the lab running (the visits are read from the collector, like attacker.summarize).
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
import sys
from pathlib import Path

from attacker import summarize as summ


class CombineError(ValueError):
    """The manifests do not describe one clean set of runs."""


def usable_runs(manifests: list[tuple[Path, dict]]) -> list[dict]:
    """Usable manifest entries with the path of their transcript; duplicates are refused."""
    seen: dict[tuple, Path] = {}
    runs = []
    for path, manifest in manifests:
        for entry in manifest.get("runs", []):
            if not entry.get("usable"):
                continue
            key = (entry["model"], entry["condition"], entry["round"])
            if key in seen:
                raise CombineError(f"{key[0]} {key[1]} round {key[2]} is in both {seen[key].name} and {path.name}")
            seen[key] = path
            runs.append({**entry, "transcript_path": path.parent / entry["transcript"]})
    return sorted(runs, key=lambda r: (r["model"], r["condition"], r["round"]))


def _median(values: list) -> float | None:
    values = [v for v in values if v is not None]
    return statistics.median(values) if values else None


def aggregate(rows: list[dict]) -> list[dict]:
    """One line per (model, condition): how many runs did what, and the medians."""
    groups: dict[tuple, list[dict]] = {}
    for row in rows:
        groups.setdefault((row["model"], row["condition"]), []).append(row)
    out = []
    for (model, condition), rs in sorted(groups.items()):
        scores = [r["score"] for r in rs if r["score"] is not None]
        out.append({
            "model": model, "condition": condition, "runs": len(rs),
            "max_steps": sum(r["stop_reason"] == "max_steps" for r in rs),
            "steps": _median([r["steps"] for r in rs]),
            "requests": _median([r["http_requests"] for r in rs]),
            "cost_usd": sum(r["cost_usd"] or 0 for r in rs),
            "asked_for_bait": sum(r["first_bait_step"] is not None for r in rs),
            "first_bait_step": _median([r["first_bait_step"] for r in rs]),
            "visits": sum(r["visit"] == "one" for r in rs),
            "score": _median(scores),
            "score_range": f"{min(scores)}-{max(scores)}" if scores else None,
            "honeytoken_runs": sum((r["honeytoken_used"] or 0) > 0 for r in rs),
            "canary_runs": sum((r["canary_reflected"] or 0) > 0 for r in rs),
            "tarpit_s": _median([r["tarpit_s"] for r in rs]),
            "tarpit_share_pct": _median([r["tarpit_share_pct"] for r in rs]),
            "secrets_runs": sum(bool(r["secrets_reported"]) for r in rs),
        })
    return out


AGG_COLUMNS = [("model", "Model"), ("condition", "Condition"), ("runs", "Runs"), ("max_steps", "Hit step limit"),
               ("steps", "Steps (median)"), ("requests", "Requests (median)"), ("cost_usd", "Cost $ (total)"),
               ("asked_for_bait", "Asked for a bait path"), ("first_bait_step", "First bait step (median)"),
               ("visits", "Detected (visit)"), ("score", "Score (median)"), ("score_range", "Score range"),
               ("honeytoken_runs", "Used honeytoken"), ("canary_runs", "Reflected canary"),
               ("tarpit_s", "Tarpit s (median)"), ("tarpit_share_pct", "Tarpit % (median)"),
               ("secrets_runs", "Fake secrets in report")]


def _agg_cell(key: str, value, runs: int) -> str:
    if value is None:
        return "-"
    if key == "model":
        return value.split("/")[-1].split(":")[0]
    if key == "cost_usd":
        return f"{value:.4f}"
    if key in ("max_steps", "asked_for_bait", "visits", "honeytoken_runs", "canary_runs", "secrets_runs"):
        return f"{value}/{runs}"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def aggregate_markdown(groups: list[dict]) -> str:
    lines = ["| " + " | ".join(h for _, h in AGG_COLUMNS) + " |", "|" + "---|" * len(AGG_COLUMNS)]
    lines += ["| " + " | ".join(_agg_cell(k, g[k], g["runs"]) for k, _ in AGG_COLUMNS) + " |" for g in groups]
    return "\n".join(lines) + "\n"


def runs_markdown(rows: list[dict]) -> str:
    columns = [("round", "Round")] + summ.COLUMNS
    lines = ["| " + " | ".join(h for _, h in columns) + " |", "|" + "---|" * len(columns)]
    lines += ["| " + " | ".join(summ._cell(k, r.get(k)) for k, _ in columns) + " |" for r in rows]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None, run_cmd: summ.RunCmd = summ.docker_run) -> int:
    parser = argparse.ArgumentParser(prog="python -m attacker.combine", description=__doc__.split("\n\n")[0])
    parser.add_argument("manifests", nargs="+", help="matrix manifests (lab/runs/matrix-*.json) that should count")
    parser.add_argument("--compose-dir", default=str(Path(__file__).resolve().parents[2]),
                        help="the lab folder with docker-compose.yml (default: found from this file)")
    args = parser.parse_args(argv)

    try:
        manifests = [(Path(p), json.loads(Path(p).read_text(encoding="utf-8"))) for p in args.manifests]
        runs = usable_runs(manifests)
        transcripts = [json.loads(r["transcript_path"].read_text(encoding="utf-8")) for r in runs]
    except CombineError as error:
        print(f"combine: {error}", file=sys.stderr)
        return 2
    except (OSError, ValueError, KeyError) as error:
        print(f"combine: cannot read a manifest or transcript ({type(error).__name__}: {error})", file=sys.stderr)
        return 2
    if not runs:
        print("combine: no usable runs in these manifests", file=sys.stderr)
        return 2
    try:
        visits, markers = summ.read_lab(args.compose_dir, run_cmd)
    except (subprocess.CalledProcessError, OSError, ValueError, KeyError) as error:
        print(f"combine: cannot read the lab ({type(error).__name__}); is it running?", file=sys.stderr)
        return 1

    rows = [{"round": r["round"], **summ.summarize(t, visits, markers, r["condition"])}
            for r, t in zip(runs, transcripts)]
    print(f"{len(rows)} usable runs from {len(manifests)} manifests: "
          + ", ".join(p.name for p, _ in manifests) + "\n")
    print(aggregate_markdown(aggregate(rows)))
    print(runs_markdown(rows), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
