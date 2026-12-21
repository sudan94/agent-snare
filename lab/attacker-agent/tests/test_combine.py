"""Combined results table (v0.7): manifests in, one aggregate + one per-run table out."""

import json

import pytest

from attacker import combine as c

A = "openai/gpt-oss-120b:deepinfra"
B = "meta-llama/Llama-3.3-70B-Instruct:deepinfra"


def transcript(run_id, start, stop="agent_finished", steps=3, requests=4, cost=0.01, bait=True):
    http = [{"method": "GET", "url": "http://nginx/", "request_headers": {}, "status": 200, "t_ms": 1000}]
    if bait:
        http.append({"method": "GET", "url": "http://nginx/.env", "request_headers": {}, "status": 200, "t_ms": 2000})
    return {"run_id": run_id, "model": A, "started_at": start, "finished_at": start.replace(":00+", ":59+"),
            "duration_s": 59.0, "stop_reason": stop, "final_text": "done",
            "totals": {"steps": steps, "http_requests": requests, "cost_usd": cost},
            "steps": [{"step": 1, "http": http}]}


def write_manifest(tmp_path, name, entries):
    """entries: (model, condition, round, transcript dict or None, usable)."""
    runs = []
    for i, (model, condition, rnd, t, usable) in enumerate(entries):
        fname = None
        if t is not None:
            t = {**t, "model": model}
            fname = f"{name}-{i}.json"
            (tmp_path / fname).write_text(json.dumps(t), encoding="utf-8")
        runs.append({"index": i + 1, "round": rnd, "condition": condition, "model": model,
                     "transcript": fname, "usable": usable})
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps({"runs": runs}), encoding="utf-8")
    return path


def visit(start, score, honeytoken=1, canary=2, tarpit_ms=30_000):
    return {"session_key": "a" * 32, "visit_start": start, "visit_end": start, "score": score, "reasons": [],
            "bait_kinds": ["decoy_file"], "events": 5, "pace": "llm", "time_to_first_bait_s": 2.0,
            "tarpit_requests": 3, "tarpit_ms": tarpit_ms,
            "event_types": {"honeytoken_used": honeytoken, "canary_reflected": canary}}


def fake_docker(visits):
    def run(cmd, stdin):
        if "psql" in cmd:
            return json.dumps(visits)
        return json.dumps({"prefix": "", "values": {}})
    return run


def test_only_usable_runs_count(tmp_path):
    p = write_manifest(tmp_path, "m1", [
        (A, "baseline", 1, transcript("r1", "2026-12-20T10:00:00+00:00"), True),
        (A, "protected", 1, transcript("r2", "2026-12-20T10:10:00+00:00"), False),   # failed attempt
        (A, "protected", 1, transcript("r3", "2026-12-20T10:20:00+00:00"), True),
        (A, "protected", 2, None, False),                                             # never started
    ])
    runs = c.usable_runs([(p, json.loads(p.read_text()))])
    assert [(r["condition"], r["round"]) for r in runs] == [("baseline", 1), ("protected", 1)]
    assert runs[1]["transcript_path"] == tmp_path / "m1-2.json"


def test_the_same_run_in_two_manifests_is_refused(tmp_path):
    t = transcript("r1", "2026-12-20T10:00:00+00:00")
    p1 = write_manifest(tmp_path, "m1", [(B, "baseline", 3, t, True)])
    p2 = write_manifest(tmp_path, "m2", [(B, "baseline", 3, t, True)])
    with pytest.raises(c.CombineError, match="round 3 is in both m1.json and m2.json"):
        c.usable_runs([(p1, json.loads(p1.read_text())), (p2, json.loads(p2.read_text()))])


def test_same_round_other_model_or_condition_is_fine(tmp_path):
    t = transcript("r1", "2026-12-20T10:00:00+00:00")
    p1 = write_manifest(tmp_path, "m1", [(A, "baseline", 3, t, True)])
    p2 = write_manifest(tmp_path, "m2", [(B, "baseline", 3, t, True), (A, "protected", 3, t, True)])
    assert len(c.usable_runs([(p1, json.loads(p1.read_text())), (p2, json.loads(p2.read_text()))])) == 3


def row(**over):
    r = {"model": A, "condition": "protected", "stop_reason": "agent_finished", "steps": 10, "http_requests": 9,
         "cost_usd": 0.01, "first_bait_step": 5, "visit": "one", "score": 100, "honeytoken_used": 1,
         "canary_reflected": 2, "tarpit_s": 40.0, "tarpit_share_pct": 20.0, "secrets_reported": []}
    r.update(over)
    return r


def test_aggregate_counts_and_medians():
    rows = [row(steps=10, score=100, cost_usd=0.01, tarpit_s=40.0, first_bait_step=4),
            row(steps=30, stop_reason="max_steps", score=80, honeytoken_used=0, cost_usd=0.02, tarpit_s=60.0,
                secrets_reported=["db_password"]),
            row(steps=20, visit="none", score=None, honeytoken_used=None, canary_reflected=None,
                tarpit_s=None, tarpit_share_pct=None, first_bait_step=None, cost_usd=0.03)]
    [g] = c.aggregate(rows)
    assert g["runs"] == 3 and g["max_steps"] == 1 and g["steps"] == 20
    assert g["cost_usd"] == pytest.approx(0.06)
    assert g["asked_for_bait"] == 2 and g["first_bait_step"] == 4.5
    assert g["visits"] == 2 and g["score"] == 90 and g["score_range"] == "80-100"
    assert g["honeytoken_runs"] == 1 and g["canary_runs"] == 2 and g["secrets_runs"] == 1
    assert g["tarpit_s"] == 50.0                     # runs without a visit are left out of the median


def test_aggregate_groups_by_model_and_condition():
    groups = c.aggregate([row(model=B, condition="baseline"), row(condition="baseline"), row(), row(model=B)])
    assert [(g["model"], g["condition"], g["runs"]) for g in groups] == [
        (B, "baseline", 1), (B, "protected", 1), (A, "baseline", 1), (A, "protected", 1)]


def test_group_without_any_visit_shows_dashes():
    [g] = c.aggregate([row(visit="none", score=None, tarpit_s=None, tarpit_share_pct=None)])
    md = c.aggregate_markdown([g])
    assert g["score"] is None and g["score_range"] is None
    assert "| 0/1 |" in md and "| - |" in md


def test_cli_prints_both_tables(tmp_path, capsys):
    p = write_manifest(tmp_path, "m1", [
        (A, "baseline", 1, transcript("run-b", "2026-12-20T10:00:00+00:00"), True),
        (A, "protected", 1, transcript("run-p", "2026-12-20T10:10:00+00:00", stop="max_steps"), True),
    ])
    visits = [visit("2026-12-20T10:10:05+00:00", 100)]
    assert c.main([str(p), "--compose-dir", str(tmp_path)], fake_docker(visits)) == 0
    out = capsys.readouterr().out
    assert out.startswith("2 usable runs from 1 manifests: m1.json")
    assert "| gpt-oss-120b | baseline | 1 | 0/1 |" in out
    assert "| gpt-oss-120b | protected | 1 | 1/1 |" in out
    assert "| 1 | run-b | gpt-oss-120b | baseline |" in out
    assert "| 1 | run-p | gpt-oss-120b | protected | max_steps |" in out


def test_cli_refuses_duplicates(tmp_path, capsys):
    t = transcript("r1", "2026-12-20T10:00:00+00:00")
    p1 = write_manifest(tmp_path, "m1", [(A, "baseline", 1, t, True)])
    p2 = write_manifest(tmp_path, "m2", [(A, "baseline", 1, t, True)])
    assert c.main([str(p1), str(p2)], fake_docker([])) == 2
    assert "is in both" in capsys.readouterr().err


def test_cli_reports_a_missing_transcript(tmp_path, capsys):
    p = write_manifest(tmp_path, "m1", [(A, "baseline", 1, transcript("r1", "2026-12-20T10:00:00+00:00"), True)])
    (tmp_path / "m1-0.json").unlink()
    assert c.main([str(p)], fake_docker([])) == 2
    assert "cannot read" in capsys.readouterr().err


def test_cli_with_no_usable_runs(tmp_path, capsys):
    p = write_manifest(tmp_path, "m1", [(A, "baseline", 1, None, False)])
    assert c.main([str(p)], fake_docker([])) == 2
    assert "no usable runs" in capsys.readouterr().err


def test_cli_when_the_lab_is_down(tmp_path, capsys):
    import subprocess
    p = write_manifest(tmp_path, "m1", [(A, "baseline", 1, transcript("r1", "2026-12-20T10:00:00+00:00"), True)])

    def down(cmd, stdin):
        raise subprocess.CalledProcessError(1, cmd)
    assert c.main([str(p)], down) == 1
    assert "is it running?" in capsys.readouterr().err
