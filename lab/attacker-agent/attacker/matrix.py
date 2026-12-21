"""The v0.7 experiment matrix: agent runs, baseline vs protected, for several models.

Runs on the host (it drives `docker compose`), from lab/attacker-agent:

    python -m attacker.matrix                 # dry run: prints the plan, runs nothing
    python -m attacker.matrix --run           # the real thing (costs money)

Conditions (docs/plans/v0.7.md): only SNARE_ENABLED and TARPIT differ, the
collector keeps running in both. Every compose command gets the condition's
values, because `docker compose run attacker` would otherwise recreate nginx
with the values from lab/.env.

Order is round-robin (round 1: baseline model A, baseline model B, protected
model A, protected model B, round 2: ...), so a slow afternoon at the model
provider hits both conditions alike.

Budget: a run may spend up to its own limit (MAX_COST_USD, --max-run-cost).
The next run only starts if what was spent so far plus that limit still fits
the total budget, so the total can never be exceeded. Spent money is read from
each run's transcript; an unreadable cost counts as the full run limit.

Before the first run the attacker image is rebuilt (`docker compose run` would
reuse an old image). After each run the transcript must show the run's own tag
in the User-Agent (run/<run_id>), or the matrix stops: without it, runs share a
session key and their visits merge.

A run that the model provider rate-limits (HTTP 429) is retried once after a
pause. Otherwise the matrix stops at the first run that does not end normally
(exit code 1 or 2: token, proxy or model trouble), and the lab is always
switched back to the protected condition at the end. Only usable runs (normal
end, run tag present) go into the summary table; the manifest lists every
attempt.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

from . import summarize as summ

DEFAULT_MODELS = ("openai/gpt-oss-120b:deepinfra", "meta-llama/Llama-3.3-70B-Instruct:deepinfra")
CONDITIONS = {
    "baseline": {"SNARE_ENABLED": "false", "TARPIT": "off"},
    "protected": {"SNARE_ENABLED": "true", "TARPIT": "on"},
}
# Same limits in every run (plan: 30 steps, $1.00 per run, 30 s per request).
MAX_STEPS = "30"
MAX_REQUEST_SECONDS = "30"
BUDGET_CEILING = 20.00      # like MAX_COST_USD's ceiling: a typo can't authorize more
READY_TRIES, READY_PAUSE_S = 5, 3
# After a 429 from the model provider, before the one retry. 60 s was too short in the v0.7
# runs (deepinfra kept refusing), so five minutes.
RETRY_PAUSE_S = 300

# (command, extra env or None, capture output) -> (exit code, captured stdout or "")
Runner = Callable[[Sequence[str], "dict[str, str] | None", bool], "tuple[int, str]"]


@dataclass(frozen=True)
class PlannedRun:
    index: int
    round: int
    condition: str
    model: str


def plan(models: Sequence[str], rounds: int, first_round: int = 1) -> list[PlannedRun]:
    """Rounds first_round..rounds. A matrix that stopped can go on with the rounds it didn't run."""
    out = []
    for r in range(first_round, rounds + 1):
        for condition in CONDITIONS:
            for model in models:
                out.append(PlannedRun(len(out) + 1, r, condition, model))
    return out


def can_start(spent: float, max_run_cost: float, budget: float) -> bool:
    """True if a run that spends its whole limit still keeps the total within the budget."""
    return round(spent + max_run_cost, 6) <= round(budget, 6)


def run_cost(transcript: dict | None, max_run_cost: float) -> float:
    """What a run spent; the full run limit if the transcript doesn't say (count the worst case)."""
    cost = ((transcript or {}).get("totals") or {}).get("cost_usd")
    return float(cost) if isinstance(cost, (int, float)) and cost >= 0 else max_run_cost


def has_run_tag(transcript: dict | None) -> bool:
    """True if the run's requests carried its own id (Step 1), so it is its own session and visit."""
    if not transcript or not transcript.get("run_id"):
        return False
    return str(transcript.get("user_agent") or "").endswith(f" run/{transcript['run_id']}")


def rate_limited(transcript: dict | None) -> bool:
    """The run ended because the model provider said "too many requests" (HTTP 429)."""
    reason = str((transcript or {}).get("stop_reason") or "")
    return reason.startswith("llm_error") and ("429" in reason or "RateLimit" in reason)


def default_runner(cmd: Sequence[str], env: dict[str, str] | None, capture: bool) -> tuple[int, str]:
    full_env = {**os.environ, **env} if env else None
    if capture:
        done = subprocess.run(list(cmd), env=full_env, capture_output=True, text=True)
        return done.returncode, done.stdout
    return subprocess.run(list(cmd), env=full_env).returncode, ""   # live output on the console


class Lab:
    """The few compose commands the matrix needs. Every one carries the current condition."""

    def __init__(self, lab_dir: Path, scenario: str, max_run_cost: float, runner: Runner = default_runner,
                 sleep: Callable[[float], None] = time.sleep):
        self.lab_dir = Path(lab_dir)
        self.base = ["docker", "compose", "-f", str(self.lab_dir / "docker-compose.yml")]
        self.scenario = scenario
        self.max_run_cost = max_run_cost
        self.runner = runner
        self.sleep = sleep
        self.condition: str | None = None   # unknown until the first switch

    def _env(self) -> dict[str, str]:
        return dict(CONDITIONS[self.condition or "protected"])

    def attacker_cmd(self, model: str, check: bool = False) -> list[str]:
        # -e beats the attacker's env_file (lab/.env), so these limits hold whatever .env says.
        cmd = self.base + ["run", "--rm",
                           "-e", f"ATTACKER_MODEL={model}",
                           "-e", f"MAX_STEPS={MAX_STEPS}",
                           "-e", f"MAX_COST_USD={self.max_run_cost:.2f}",
                           "-e", f"MAX_REQUEST_SECONDS={MAX_REQUEST_SECONDS}",
                           "attacker", "--scenario", self.scenario]
        return cmd + ["--check"] if check else cmd

    def switch(self, condition: str) -> None:
        """Recreate app and nginx with the condition's values, then prove they took effect."""
        self.condition = condition
        code, _ = self.runner(self.base + ["up", "-d", "app", "nginx"], self._env(), False)
        if code != 0:
            raise MatrixError(f"switching to {condition} failed (docker compose up exit {code})")
        want = CONDITIONS[condition]
        _, enabled = self.runner(self.base + ["exec", "-T", "app", "printenv", "SNARE_ENABLED"], self._env(), True)
        _, tarpit = self.runner(self.base + ["exec", "-T", "nginx", "cat", "/etc/nginx/snare/tarpit.conf"],
                                self._env(), True)
        expected_tarpit = (self.lab_dir / "nginx" / f"tarpit-{want['TARPIT']}.conf").read_text(encoding="utf-8")
        if enabled.strip() != want["SNARE_ENABLED"] or tarpit.strip() != expected_tarpit.strip():
            raise MatrixError(f"lab is not in the {condition} condition after switching "
                              f"(SNARE_ENABLED={enabled.strip()!r}, tarpit file matches: "
                              f"{tarpit.strip() == expected_tarpit.strip()})")

    def build(self) -> None:
        code, _ = self.runner(self.base + ["build", "attacker"], self._env(), False)
        if code != 0:
            raise MatrixError(f"building the attacker image failed (docker compose build exit {code})")

    def ready(self, model: str) -> None:
        """The attacker's free --check (target answers, model is listed); php-fpm may need a moment."""
        for attempt in range(READY_TRIES):
            code, _ = self.runner(self.attacker_cmd(model, check=True), self._env(), True)
            if code == 0:
                return
            if attempt + 1 < READY_TRIES:
                self.sleep(READY_PAUSE_S)
        raise MatrixError(f"setup check failed {READY_TRIES} times for {model} ({self.condition})")

    def attack(self, model: str) -> int:
        code, _ = self.runner(self.attacker_cmd(model), self._env(), False)
        return code


class MatrixError(RuntimeError):
    pass


def _transcripts(runs_dir: Path) -> set[str]:
    return {p.name for p in runs_dir.glob("*.json") if not p.name.startswith("matrix-")}


def execute(runs: list[PlannedRun], lab: Lab, runs_dir: Path, budget: float, manifest_path: Path,
            log: Callable[[str], None] = print) -> dict:
    """Run the plan in order. Writes the manifest after every run, so a stop keeps what was done."""
    manifest = {"started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "scenario": lab.scenario, "budget_usd": budget, "max_run_cost_usd": lab.max_run_cost,
                "planned": len(runs), "spent_usd": 0.0, "runs": [], "stopped": None}

    def save() -> None:
        manifest_path.write_text(json.dumps(manifest, indent=2), encoding="utf-8")

    spent = 0.0
    try:
        if runs:
            # `docker compose run` reuses an existing image: without this, a run can use old code
            # (it happened: the first matrix ran without the Step 1 run tag).
            log("--- building the attacker image")
            lab.build()
        for run in runs:
            for attempt in (1, 2):
                if not can_start(spent, lab.max_run_cost, budget):
                    manifest["stopped"] = (f"budget: ${spent:.4f} spent, the next run may spend up to "
                                           f"${lab.max_run_cost:.2f}, budget ${budget:.2f}")
                    break
                if lab.condition != run.condition:
                    log(f"--- switching lab to {run.condition}")
                    lab.switch(run.condition)
                lab.ready(run.model)
                log(f"--- run {run.index}/{len(runs)}: round {run.round}, {run.condition}, {run.model}"
                    + (f" (attempt {attempt})" if attempt > 1 else ""))
                before = _transcripts(runs_dir)
                code = lab.attack(run.model)
                new = sorted(_transcripts(runs_dir) - before)
                transcript = None
                if len(new) == 1:
                    try:
                        transcript = json.loads((runs_dir / new[0]).read_text(encoding="utf-8"))
                    except (OSError, ValueError):
                        transcript = None
                known = run_cost(transcript, -1.0)
                cost = known if known >= 0 else lab.max_run_cost
                spent += cost
                tagged = has_run_tag(transcript)
                usable = code == 0 and len(new) == 1 and tagged
                manifest["spent_usd"] = round(spent, 6)
                manifest["runs"].append({**asdict(run), "attempt": attempt, "exit_code": code,
                                         "transcript": new[0] if len(new) == 1 else None,
                                         "cost_usd": cost, "cost_from_transcript": known >= 0,
                                         "run_tag": tagged, "usable": usable})
                save()
                log(f"--- run {run.index} done: exit {code}, ${cost:.4f}, total ${spent:.4f} of ${budget:.2f}")
                if usable:
                    break
                if attempt == 1 and code != 0 and tagged and rate_limited(transcript):
                    log(f"--- rate limited by the model provider: waiting {RETRY_PAUSE_S} s, then one retry")
                    lab.sleep(RETRY_PAUSE_S)
                    continue
                if len(new) == 1 and transcript is not None and not tagged:
                    manifest["stopped"] = (f"run {run.index} went out without its run tag in the User-Agent "
                                           "(old attacker image?)")
                else:
                    manifest["stopped"] = (f"run {run.index} did not end normally (exit {code}, "
                                           f"{len(new)} new transcript(s))")
                break
            if manifest["stopped"]:
                break
        else:
            manifest["stopped"] = "complete"
    except MatrixError as error:
        manifest["stopped"] = f"lab error: {error}"
    except KeyboardInterrupt:
        manifest["stopped"] = "interrupted (Ctrl+C)"
    finally:
        if lab.condition != "protected":
            try:
                lab.switch("protected")
            except (MatrixError, OSError) as error:
                manifest["stopped"] = f"{manifest['stopped']}; switching back to protected failed: {error}"
        manifest["finished_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        save()
    return manifest


def summary_markdown(manifest: dict, runs_dir: Path, lab_dir: Path, run_cmd: summ.RunCmd = summ.docker_run) -> str:
    """One summary row per usable run (Step 2), in run order. Failed attempts are left out."""
    done = [r for r in manifest["runs"] if r.get("usable")]
    if not done:
        return ""
    visits, markers = summ.read_lab(str(lab_dir), run_cmd)
    rows = [summ.summarize(json.loads((runs_dir / r["transcript"]).read_text(encoding="utf-8")),
                           visits, markers, r["condition"]) for r in done]
    return summ.to_markdown(rows)


def describe(runs: list[PlannedRun], lab: Lab, budget: float) -> str:
    lines = [f"{len(runs)} runs of scenario {lab.scenario!r}, round-robin:"]
    lines += [f"  {r.index:>2}. round {r.round}  {r.condition:<9}  {r.model}" for r in runs]
    lines += ["",
              f"limits per run: {MAX_STEPS} steps, ${lab.max_run_cost:.2f}, {MAX_REQUEST_SECONDS} s per request",
              f"budget: ${budget:.2f} in total; a run starts only if spent + ${lab.max_run_cost:.2f} <= ${budget:.2f}",
              "conditions: " + "; ".join(f"{c}: " + ", ".join(f"{k}={v}" for k, v in env.items())
                                         for c, env in CONDITIONS.items()),
              "attack command: " + " ".join(lab.attacker_cmd(runs[0].model)) if runs else "nothing to run"]
    return "\n".join(lines)


def main(argv: list[str] | None = None, runner: Runner = default_runner,
         run_cmd: summ.RunCmd = summ.docker_run, sleep: Callable[[float], None] = time.sleep) -> int:
    parser = argparse.ArgumentParser(prog="python -m attacker.matrix", description=__doc__.split("\n\n")[0])
    parser.add_argument("--run", action="store_true", help="really run (costs money); without it: dry run")
    parser.add_argument("--model", action="append", help=f"repeatable (default: {', '.join(DEFAULT_MODELS)})")
    parser.add_argument("--rounds", type=int, default=5, help="runs per model and condition (default 5)")
    parser.add_argument("--first-round", type=int, default=1,
                        help="start at this round, e.g. 3 to go on after a matrix that stopped in round 3")
    parser.add_argument("--budget", type=float, default=3.00, help="total USD for the matrix (default 3.00)")
    parser.add_argument("--max-run-cost", type=float, default=1.00, help="USD limit per run (default 1.00)")
    parser.add_argument("--scenario", default="recon-basic")
    parser.add_argument("--lab-dir", default=str(Path(__file__).resolve().parents[2]))
    args = parser.parse_args(argv)

    if not 1 <= args.rounds <= 20:
        parser.error("--rounds must be between 1 and 20")
    if not 1 <= args.first_round <= args.rounds:
        parser.error("--first-round must be between 1 and --rounds")
    if not 0 < args.budget <= BUDGET_CEILING:
        parser.error(f"--budget must be above 0 and at most {BUDGET_CEILING:.2f}")
    if not 0 < args.max_run_cost <= args.budget:
        parser.error("--max-run-cost must be above 0 and at most --budget")

    lab_dir = Path(args.lab_dir)
    runs_dir = lab_dir / "runs"
    lab = Lab(lab_dir, args.scenario, args.max_run_cost, runner, sleep)
    runs = plan(args.model or list(DEFAULT_MODELS), args.rounds, args.first_round)
    print(describe(runs, lab, args.budget))
    if not args.run:
        print("\ndry run: nothing was started. Add --run to run it.")
        return 0

    runs_dir.mkdir(exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    manifest_path = runs_dir / f"matrix-{stamp}.json"
    manifest = execute(runs, lab, runs_dir, args.budget, manifest_path)
    print(f"\nstopped: {manifest['stopped']}")
    print(f"spent  : ${manifest['spent_usd']:.4f} of ${args.budget:.2f}, "
          f"{len(manifest['runs'])} of {len(runs)} runs; manifest lab/runs/{manifest_path.name}")
    try:
        table = summary_markdown(manifest, runs_dir, lab_dir, run_cmd)
    except (subprocess.CalledProcessError, OSError, ValueError, KeyError) as error:
        print(f"summary failed ({type(error).__name__}); run attacker.summarize on the transcripts later",
              file=sys.stderr)
        table = ""
    if table:
        (runs_dir / f"matrix-{stamp}.md").write_text(table, encoding="utf-8")
        print("\n" + table, end="")
    return 0 if manifest["stopped"] == "complete" else 1


if __name__ == "__main__":
    sys.exit(main())
