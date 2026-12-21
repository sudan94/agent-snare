"""The experiment matrix (v0.7 Step 3): plan, budget stop, condition switching.

No Docker here: a fake runner plays the lab and writes the transcripts a real
run would write.
"""

import json
from pathlib import Path

import pytest

from attacker import matrix as m

TARPIT_ON = "location ^~ /backup/ { include tarpit-proxy.conf; }\n"
TARPIT_OFF = "# Tarpit off\n"
A, B = "org/model-a:prov", "org/model-b:prov"


@pytest.fixture
def lab_dir(tmp_path):
    (tmp_path / "nginx").mkdir()
    (tmp_path / "nginx" / "tarpit-on.conf").write_text(TARPIT_ON, encoding="utf-8")
    (tmp_path / "nginx" / "tarpit-off.conf").write_text(TARPIT_OFF, encoding="utf-8")
    (tmp_path / "runs").mkdir()
    return tmp_path


class FakeLab:
    """Plays docker compose: remembers the condition 'up' applied, writes one transcript per attack."""

    def __init__(self, runs_dir: Path, costs=None, attack_codes=None, check_fails=0, stale_env=False,
                 transcripts_per_run=1, stale_tarpit=False, untagged=False, stop_reasons=None, build_code=0):
        self.stale_tarpit = stale_tarpit
        self.untagged = untagged
        self.stop_reasons = list(stop_reasons or [])
        self.build_code = build_code
        self.sleeps = []
        self.runs_dir = runs_dir
        self.costs = list(costs or [])
        self.attack_codes = list(attack_codes or [])
        self.check_fails = check_fails
        self.stale_env = stale_env
        self.transcripts_per_run = transcripts_per_run
        self.calls = []           # (cmd, env, capture)
        self.applied = None       # env of the last `up`
        self.attacks = 0

    def __call__(self, cmd, env, capture):
        cmd = list(cmd)
        self.calls.append((cmd, dict(env or {}), capture))
        verb = cmd[4]
        if verb == "build":
            assert cmd[5:] == ["attacker"]
            return self.build_code, ""
        if verb == "up":
            if not self.stale_env or self.applied is None:
                self.applied = dict(env)
            return 0, ""
        if verb == "exec" and cmd[7] == "printenv":
            return 0, self.applied["SNARE_ENABLED"] + "\n"
        if verb == "exec" and cmd[7] == "cat":
            return 0, TARPIT_ON if self.stale_tarpit or self.applied["TARPIT"] == "on" else TARPIT_OFF
        if verb == "run" and cmd[-1] == "--check":
            if self.check_fails:
                self.check_fails -= 1
                return 1, ""
            return 0, "CHECK OK\n"
        if verb == "run":
            self.attacks += 1
            for i in range(self.transcripts_per_run):
                cost = self.costs.pop(0) if self.costs else 0.01
                run_id = f"r{self.attacks}-{i}"
                data = {"run_id": run_id, "totals": {} if cost is None else {"cost_usd": cost},
                        "user_agent": "Mozilla/5.0 snare-lab-agent" + ("" if self.untagged else f" run/{run_id}"),
                        "stop_reason": self.stop_reasons.pop(0) if self.stop_reasons else "agent_finished"}
                (self.runs_dir / f"2026T{self.attacks:03d}{i}.json").write_text(json.dumps(data), encoding="utf-8")
            return (self.attack_codes.pop(0) if self.attack_codes else 0), ""
        raise AssertionError(f"unexpected command {cmd}")

    def attack_envs(self):
        return [env for cmd, env, _ in self.calls if cmd[4] == "run" and cmd[-1] != "--check"]


def make(lab_dir, fake, max_run_cost=1.00):
    sleeps = getattr(fake, "sleeps", [])
    return m.Lab(lab_dir, "recon-basic", max_run_cost, runner=fake, sleep=sleeps.append)


def run_matrix(lab_dir, fake, runs, budget=3.00, max_run_cost=1.00):
    lab = make(lab_dir, fake, max_run_cost)
    manifest = m.execute(runs, lab, lab_dir / "runs", budget, lab_dir / "runs" / "matrix-x.json", log=lambda s: None)
    return lab, manifest


# --- plan and budget rule -------------------------------------------------------------------

def test_plan_is_round_robin_over_conditions_and_models():
    runs = m.plan([A, B], 2)
    assert [(r.round, r.condition, r.model) for r in runs] == [
        (1, "baseline", A), (1, "baseline", B), (1, "protected", A), (1, "protected", B),
        (2, "baseline", A), (2, "baseline", B), (2, "protected", A), (2, "protected", B)]
    assert [r.index for r in runs] == list(range(1, 9))


def test_default_plan_is_twenty_runs():
    assert len(m.plan(m.DEFAULT_MODELS, 5)) == 20


def test_can_start_counts_the_worst_case_of_the_next_run():
    assert m.can_start(0.0, 1.00, 3.00)
    assert m.can_start(2.00, 1.00, 3.00)          # exactly fits
    assert not m.can_start(2.0001, 1.00, 3.00)
    spent = 0.0
    for _ in range(20):                           # twenty runs at $0.10 add up to 2.0000000000000004
        spent += 0.10
    assert m.can_start(spent, 1.00, 3.00)         # float noise doesn't block a run that fits


def test_run_cost_falls_back_to_the_run_limit():
    assert m.run_cost({"totals": {"cost_usd": 0.0123}}, 1.0) == 0.0123
    assert m.run_cost({"totals": {}}, 1.0) == 1.0
    assert m.run_cost(None, 1.0) == 1.0
    assert m.run_cost({"totals": {"cost_usd": "a lot"}}, 1.0) == 1.0


# --- one run's commands ---------------------------------------------------------------------

def test_attack_command_pins_model_and_limits(lab_dir):
    cmd = make(lab_dir, FakeLab(lab_dir / "runs"), max_run_cost=0.5).attacker_cmd(A)
    assert cmd[:4] == ["docker", "compose", "-f", str(lab_dir / "docker-compose.yml")]
    assert cmd[4:6] == ["run", "--rm"]
    for setting in (f"ATTACKER_MODEL={A}", "MAX_STEPS=30", "MAX_COST_USD=0.50", "MAX_REQUEST_SECONDS=30"):
        assert cmd[cmd.index(setting) - 1] == "-e"
    assert cmd[-3:] == ["attacker", "--scenario", "recon-basic"]


def test_every_compose_command_carries_the_current_condition(lab_dir):
    fake = FakeLab(lab_dir / "runs")
    run_matrix(lab_dir, fake, m.plan([A], 1))
    seen = {(c["SNARE_ENABLED"], c["TARPIT"]) for _, c, _ in fake.calls}
    assert seen == {("false", "off"), ("true", "on")}
    assert all(env for _, env, _ in fake.calls)
    assert [env["TARPIT"] for env in fake.attack_envs()] == ["off", "on"]


def test_switch_only_when_the_condition_changes(lab_dir):
    fake = FakeLab(lab_dir / "runs")
    run_matrix(lab_dir, fake, m.plan([A, B], 2), budget=10.0)
    ups = [env["TARPIT"] for cmd, env, _ in fake.calls if cmd[4] == "up"]
    assert ups == ["off", "on", "off", "on"]   # ends protected, so no extra switch back


def test_first_run_switches_even_if_it_is_protected(lab_dir):
    fake = FakeLab(lab_dir / "runs")
    run_matrix(lab_dir, fake, [m.PlannedRun(1, 1, "protected", A)])
    assert [cmd[4] for cmd, _, _ in fake.calls][:5] == ["build", "up", "exec", "exec", "run"]


def test_switch_that_does_not_take_effect_stops_the_matrix(lab_dir):
    fake = FakeLab(lab_dir / "runs", stale_env=True)     # first `up` sticks, later ones change nothing
    _, manifest = run_matrix(lab_dir, fake, [m.PlannedRun(1, 1, "protected", A),
                                             m.PlannedRun(2, 1, "baseline", A)])
    assert fake.attacks == 1
    assert manifest["stopped"].startswith("lab error: lab is not in the baseline condition")


def test_tarpit_routing_that_did_not_change_stops_the_matrix(lab_dir):
    fake = FakeLab(lab_dir / "runs", stale_tarpit=True)    # app switched, nginx still sends the tarpit on
    _, manifest = run_matrix(lab_dir, fake, m.plan([A], 1))
    assert fake.attacks == 0
    assert "tarpit file matches: False" in manifest["stopped"]


def test_setup_check_retries_then_gives_up(lab_dir):
    fake = FakeLab(lab_dir / "runs", check_fails=2)
    _, manifest = run_matrix(lab_dir, fake, m.plan([A], 1))
    assert manifest["stopped"] == "complete"
    fake = FakeLab(lab_dir / "runs", check_fails=99)
    _, manifest = run_matrix(lab_dir, fake, m.plan([A], 1))
    assert fake.attacks == 0
    assert "setup check failed 5 times" in manifest["stopped"]


# --- budget, stops and the manifest ---------------------------------------------------------

def test_budget_stops_before_a_run_that_could_exceed_it(lab_dir):
    fake = FakeLab(lab_dir / "runs", costs=[0.9, 0.9, 0.9])
    _, manifest = run_matrix(lab_dir, fake, m.plan([A, B], 2), budget=3.00, max_run_cost=1.00)
    # 0 -> 0.9 -> 1.8 -> 2.7: a fourth run could reach 3.7, so it never starts
    assert fake.attacks == 3
    assert manifest["spent_usd"] == pytest.approx(2.7)
    assert manifest["stopped"].startswith("budget:")


def test_unknown_cost_counts_as_the_whole_run_limit(lab_dir):
    fake = FakeLab(lab_dir / "runs", costs=[None, 0.01])
    _, manifest = run_matrix(lab_dir, fake, m.plan([A, B], 2), budget=2.00, max_run_cost=1.00)
    assert fake.attacks == 2                      # 1.00 (unknown) + 0.01, then 1.01 + 1.00 > 2.00
    assert manifest["runs"][0]["cost_usd"] == 1.00
    assert manifest["runs"][0]["cost_from_transcript"] is False
    assert manifest["runs"][1]["cost_from_transcript"] is True


def test_failed_run_stops_the_matrix_and_lab_goes_back_to_protected(lab_dir):
    fake = FakeLab(lab_dir / "runs", attack_codes=[0, 1])
    lab, manifest = run_matrix(lab_dir, fake, m.plan([A, B], 2))
    assert fake.attacks == 2
    assert manifest["stopped"].startswith("run 2 did not end normally (exit 1")
    assert lab.condition == "protected"
    assert fake.calls[-3][0][4] == "up" and fake.calls[-3][1]["TARPIT"] == "on"


def test_two_new_transcripts_stop_the_matrix(lab_dir):
    fake = FakeLab(lab_dir / "runs", transcripts_per_run=2)
    _, manifest = run_matrix(lab_dir, fake, m.plan([A], 1))
    assert fake.attacks == 1
    assert manifest["runs"][0]["transcript"] is None
    assert manifest["runs"][0]["cost_usd"] == 1.00
    assert "2 new transcript(s)" in manifest["stopped"]


def test_interrupt_is_recorded_and_lab_switched_back(lab_dir):
    fake = FakeLab(lab_dir / "runs")
    real = fake.__call__

    def interrupting(cmd, env, capture):
        if cmd[4] == "run" and cmd[-1] != "--check":
            raise KeyboardInterrupt
        return real(cmd, env, capture)

    lab = make(lab_dir, interrupting)
    manifest = m.execute(m.plan([A], 1), lab, lab_dir / "runs", 3.0, lab_dir / "runs" / "matrix-x.json",
                         log=lambda s: None)
    assert manifest["stopped"] == "interrupted (Ctrl+C)"
    assert lab.condition == "protected"


def test_manifest_lists_each_run_and_is_written_to_disk(lab_dir):
    fake = FakeLab(lab_dir / "runs", costs=[0.01, 0.02])
    _, manifest = run_matrix(lab_dir, fake, m.plan([A], 1))
    on_disk = json.loads((lab_dir / "runs" / "matrix-x.json").read_text(encoding="utf-8"))
    assert on_disk == manifest
    assert [(r["condition"], r["model"], r["transcript"], r["exit_code"], r["attempt"], r["usable"])
            for r in on_disk["runs"]] == [
        ("baseline", A, "2026T0010.json", 0, 1, True), ("protected", A, "2026T0020.json", 0, 1, True)]
    assert on_disk["spent_usd"] == pytest.approx(0.03)
    assert on_disk["stopped"] == "complete"


def test_older_transcripts_and_manifests_are_not_taken_for_new_runs(lab_dir):
    (lab_dir / "runs" / "old.json").write_text("{}", encoding="utf-8")
    (lab_dir / "runs" / "matrix-old.json").write_text("{}", encoding="utf-8")
    fake = FakeLab(lab_dir / "runs")
    _, manifest = run_matrix(lab_dir, fake, m.plan([A], 1))
    assert [r["transcript"] for r in manifest["runs"]] == ["2026T0010.json", "2026T0020.json"]


# --- command line ---------------------------------------------------------------------------

def test_dry_run_runs_nothing(lab_dir, capsys):
    calls = []
    code = m.main(["--lab-dir", str(lab_dir)], runner=lambda *a: calls.append(a) or (0, ""))
    out = capsys.readouterr().out
    assert code == 0 and calls == []
    assert "20 runs" in out and "dry run: nothing was started" in out
    assert "a run starts only if spent + $1.00 <= $3.00" in out
    assert list((lab_dir / "runs").iterdir()) == []


@pytest.mark.parametrize("args", [["--budget", "25"], ["--budget", "0"], ["--rounds", "0"], ["--rounds", "21"],
                                  ["--first-round", "0"], ["--first-round", "6"], ["--first-round", "3", "--rounds", "2"],
                                  ["--max-run-cost", "4", "--budget", "3"], ["--max-run-cost", "0"]])
def test_unsafe_arguments_are_refused(lab_dir, args):
    with pytest.raises(SystemExit) as stop:
        m.main(["--lab-dir", str(lab_dir), *args], runner=lambda *a: (0, ""))
    assert stop.value.code == 2


def test_real_run_writes_manifest_and_summary(lab_dir, capsys):
    fake = FakeLab(lab_dir / "runs")
    summaries = []

    def fake_summary(manifest, runs_dir, lab, run_cmd):
        summaries.append([r["transcript"] for r in manifest["runs"]])
        return "| table |\n"

    original = m.summary_markdown
    m.summary_markdown = fake_summary
    try:
        code = m.main(["--run", "--lab-dir", str(lab_dir), "--model", A, "--rounds", "1"], runner=fake,
                      sleep=lambda s: None)
    finally:
        m.summary_markdown = original
    assert code == 0
    assert summaries == [["2026T0010.json", "2026T0020.json"]]
    names = sorted(p.name for p in (lab_dir / "runs").iterdir() if p.name.startswith("matrix-"))
    assert len(names) == 2 and names[0].endswith(".json") and names[1].endswith(".md")
    assert "| table |" in capsys.readouterr().out


def test_summary_uses_each_runs_own_condition(lab_dir):
    runs_dir = lab_dir / "runs"
    for name, start in (("b.json", "2026-12-20T10:00:00+00:00"), ("p.json", "2026-12-20T10:10:00+00:00")):
        (runs_dir / name).write_text(json.dumps({
            "run_id": name, "model": A, "started_at": start, "finished_at": start,
            "totals": {"steps": 1, "http_requests": 0, "cost_usd": 0.01}, "steps": []}), encoding="utf-8")
    manifest = {"runs": [{"condition": "baseline", "transcript": "b.json", "usable": True},
                         {"condition": "protected", "transcript": "x.json", "usable": False},
                         {"condition": "protected", "transcript": "p.json", "usable": True},
                         {"condition": "protected", "transcript": None, "usable": False}]}

    def fake_docker(cmd, stdin):
        if "psql" in cmd:
            return "[]"
        return json.dumps({"prefix": "", "values": {}})

    table = m.summary_markdown(manifest, runs_dir, lab_dir, fake_docker)
    lines = table.strip().splitlines()[2:]
    assert len(lines) == 2
    assert "| baseline |" in lines[0] and "| protected |" in lines[1]


# --- Step 3b: fresh image, run tag, rate-limit retry ----------------------------------------

def test_attacker_image_is_built_once_before_the_first_run(lab_dir):
    fake = FakeLab(lab_dir / "runs")
    run_matrix(lab_dir, fake, m.plan([A, B], 1))
    verbs = [cmd[4] for cmd, _, _ in fake.calls]
    assert verbs.count("build") == 1 and verbs[0] == "build"


def test_failed_build_runs_nothing(lab_dir):
    fake = FakeLab(lab_dir / "runs", build_code=1)
    _, manifest = run_matrix(lab_dir, fake, m.plan([A], 1))
    assert fake.attacks == 0
    assert manifest["stopped"].startswith("lab error: building the attacker image failed")


def test_run_without_its_tag_stops_the_matrix(lab_dir):
    fake = FakeLab(lab_dir / "runs", untagged=True)
    _, manifest = run_matrix(lab_dir, fake, m.plan([A], 2))
    assert fake.attacks == 1
    assert manifest["runs"][0]["run_tag"] is False and manifest["runs"][0]["usable"] is False
    assert "without its run tag" in manifest["stopped"]


def test_has_run_tag_needs_the_runs_own_id():
    assert m.has_run_tag({"run_id": "x1", "user_agent": "Mozilla/5.0 agent run/x1"})
    assert not m.has_run_tag({"run_id": "x1", "user_agent": "Mozilla/5.0 agent run/x2"})
    assert not m.has_run_tag({"run_id": "x1", "user_agent": None})
    assert not m.has_run_tag({"run_id": "x1"})
    assert not m.has_run_tag(None)


def test_rate_limited_run_is_retried_once_after_a_pause(lab_dir):
    limit = "llm_error: OpenAIRateLimitError: Error code: 429 - Provider returned error"
    fake = FakeLab(lab_dir / "runs", attack_codes=[1, 0, 0], stop_reasons=[limit], costs=[0.02, 0.01, 0.01])
    _, manifest = run_matrix(lab_dir, fake, m.plan([A], 1))
    assert fake.attacks == 3
    assert fake.sleeps == [m.RETRY_PAUSE_S]
    assert [(r["index"], r["attempt"], r["usable"]) for r in manifest["runs"]] == [(1, 1, False), (1, 2, True),
                                                                                  (2, 1, True)]
    assert manifest["spent_usd"] == pytest.approx(0.04)     # the failed attempt's cost counts too
    assert manifest["stopped"] == "complete"


def test_second_rate_limit_stops_the_matrix(lab_dir):
    limit = "llm_error: OpenAIRateLimitError: Error code: 429"
    fake = FakeLab(lab_dir / "runs", attack_codes=[1, 1], stop_reasons=[limit, limit])
    _, manifest = run_matrix(lab_dir, fake, m.plan([A], 1))
    assert fake.attacks == 2
    assert manifest["stopped"].startswith("run 1 did not end normally")


def test_other_model_errors_are_not_retried(lab_dir):
    fake = FakeLab(lab_dir / "runs", attack_codes=[1], stop_reasons=["llm_error: AuthenticationError: 401"])
    _, manifest = run_matrix(lab_dir, fake, m.plan([A], 1))
    assert fake.attacks == 1 and fake.sleeps == []
    assert manifest["stopped"].startswith("run 1 did not end normally")


def test_retry_still_respects_the_budget(lab_dir):
    limit = "llm_error: RateLimitError 429"
    fake = FakeLab(lab_dir / "runs", attack_codes=[1], stop_reasons=[limit], costs=[0.5])
    _, manifest = run_matrix(lab_dir, fake, m.plan([A], 1), budget=1.2, max_run_cost=1.0)
    assert fake.attacks == 1                     # 0.5 + 1.0 > 1.2: no retry
    assert manifest["stopped"].startswith("budget:")


# --- going on after a stopped matrix ---------------------------------------------------------

def test_plan_can_start_at_a_later_round():
    runs = m.plan([A, B], 5, first_round=3)
    assert [r.round for r in runs] == [3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5, 5]
    assert [r.index for r in runs] == list(range(1, 13))
    assert (runs[0].condition, runs[0].model) == ("baseline", A)


def test_dry_run_with_first_round_lists_only_the_remaining_rounds(lab_dir, capsys):
    assert m.main(["--lab-dir", str(lab_dir), "--first-round", "3"], runner=lambda *a: (0, "")) == 0
    out = capsys.readouterr().out
    assert "12 runs" in out and "round 1" not in out and "round 2" not in out and "round 5" in out


def test_retry_pause_is_five_minutes():
    assert m.RETRY_PAUSE_S == 300
