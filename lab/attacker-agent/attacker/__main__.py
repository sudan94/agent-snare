"""Command line entry point.

    python -m attacker --scenario recon-basic          # real run (costs money)
    python -m attacker --scenario recon-basic --check  # free: checks setup, no model call

In the lab this runs via:  docker compose run --rm attacker --scenario recon-basic
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

import httpx

from .agent import load_scenario, make_llm, run_agent
from .budget import Budget
from .config import ConfigError, load_config
from .http_tool import DEFAULT_USER_AGENT, HttpTool, agent_user_agent
from .transcript import Transcript

SCENARIO_NAME = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
# Stop reasons that mean "the run worked" (the agent finished or a limit ended it).
NORMAL_STOPS = ("agent_finished", "max_steps", "max_total_tokens", "max_cost_usd")


def make_http(cfg, run_id: str | None = None) -> HttpTool:
    """The tool for the target, with the run's limits. One place, used by --check and the run.
    A run passes its id, so its requests carry it in the User-Agent (own session per run)."""
    user_agent = agent_user_agent(run_id) if run_id else DEFAULT_USER_AGENT
    return HttpTool(cfg.target_base_url, max_request_seconds=cfg.max_request_seconds, user_agent=user_agent)


def print_event(event: dict) -> None:
    """Short live progress on the console; the transcript has the full detail."""
    if event["type"] == "llm_call":
        b = event["budget"]
        calls = ", ".join(f"{c['args'].get('method', '?')} {c['args'].get('url', '?')}"
                          for c in event["tool_calls"]) or "(no tool call)"
        print(f"[step {event['step']:>2}] {calls}   "
              f"tokens={b['total_tokens']:,} cost=${b['cost_usd']:.4f}", flush=True)
    elif event["type"] == "http":
        outcome = event["error"] or f"HTTP {event['status']} ({event['body_chars']} chars, {event['elapsed_ms']} ms)"
        print(f"          -> {event['method']} {event['url']}: {outcome}", flush=True)


def check(cfg, scenario_path: Path) -> int:
    """Verify the setup without calling the model. Returns an exit code."""
    ok = True
    print(f"scenario : {scenario_path} ({len(load_scenario(scenario_path))} chars)")
    print(f"model    : {cfg.model}  (${cfg.price_input_per_mtok}/${cfg.price_output_per_mtok} per M tokens)")
    print(f"limits   : {cfg.max_steps} steps, {cfg.max_total_tokens:,} tokens, ${cfg.max_cost_usd}")

    status = make_http(cfg).request("GET", "/")
    print(f"target   : GET {cfg.target_base_url}/ -> {status.status or status.error}")
    ok &= status.status == 200

    # Listing models is free and proves token + proxy + allowlist. trust_env=True: use HTTPS_PROXY.
    try:
        resp = httpx.get(f"{cfg.llm_base_url}/models", timeout=20, trust_env=True,
                         headers={"Authorization": f"Bearer {cfg.hf_token}"})
        print(f"llm api  : GET {cfg.llm_base_url}/models -> HTTP {resp.status_code}")
        ok &= resp.status_code == 200
        model_id = cfg.model.split(":")[0]
        listed = resp.status_code == 200 and any(m.get("id") == model_id for m in resp.json().get("data", []))
        print(f"model    : {model_id} {'is listed' if listed else 'NOT listed'} on the router")
        ok &= listed
    except httpx.HTTPError as exc:
        print(f"llm api  : FAILED {type(exc).__name__}: {exc}")
        ok = False

    # Note: the router also lists models without a valid token, so this does not prove the
    # token works. A bad token shows up as llm_error (HTTP 401) on the first real step.
    print("CHECK OK" if ok else "CHECK FAILED")
    return 0 if ok else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m attacker", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenario", required=True, help="scenario name = file name in the scenarios dir, without .md")
    parser.add_argument("--scenarios-dir", default="/scenarios")
    parser.add_argument("--runs-dir", default="/runs")
    parser.add_argument("--check", action="store_true", help="check the setup without calling the model")
    args = parser.parse_args(argv)

    if not SCENARIO_NAME.match(args.scenario):
        print(f"error: invalid scenario name {args.scenario!r} (use a-z, 0-9, - and _)", file=sys.stderr)
        return 2
    scenario_path = Path(args.scenarios_dir) / f"{args.scenario}.md"
    if not scenario_path.is_file():
        available = sorted(p.stem for p in Path(args.scenarios_dir).glob("*.md"))
        print(f"error: no scenario {scenario_path} (available: {', '.join(available) or 'none'})", file=sys.stderr)
        return 2
    try:
        cfg = load_config()
    except ConfigError as exc:
        print(f"config error: {exc}", file=sys.stderr)
        return 2

    if args.check:
        return check(cfg, scenario_path)

    scenario = load_scenario(scenario_path)
    transcript = Transcript(args.runs_dir, cfg, args.scenario, scenario)
    print(f"run {transcript.run_id}: {cfg.model} vs {cfg.target_base_url} "
          f"(limits: {cfg.max_steps} steps, {cfg.max_total_tokens:,} tokens, ${cfg.max_cost_usd})", flush=True)

    def on_event(event: dict) -> None:
        transcript.on_event(event)
        print_event(event)

    http = make_http(cfg, transcript.run_id)
    transcript.record_user_agent(http.user_agent)
    try:
        result = run_agent(make_llm(cfg), http, Budget.from_config(cfg), scenario, on_event=on_event)
    finally:
        http.close()

    b = result.budget
    print(f"\nstopped: {result.stop_reason}")
    print(f"totals : {b['steps']} steps, {b['total_tokens']:,} tokens, ${b['cost_usd']:.4f}")
    if result.final_text:
        print(f"\nagent summary:\n{result.final_text}")
    print(f"\ntranscript: lab/runs/{transcript.path.name}")
    return 0 if result.stop_reason in NORMAL_STOPS else 1


if __name__ == "__main__":
    sys.exit(main())
