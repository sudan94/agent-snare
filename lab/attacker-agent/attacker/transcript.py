"""One JSON transcript per agent run, written to lab/runs/.

Pass `Transcript.on_event` to run_agent(); it collects the agent's events and groups them
by step:

    steps: [{step, t_ms, reasoning, tool_calls, usage, budget, http: [request, ...]}]
    (a step where the model wrote a request as text instead of a tool call also has
    "text_tool_call": true; totals.text_tool_calls counts them)

The file is (re)written after every step, so a run that crashes or is killed (Ctrl+C)
still leaves a transcript behind. Writes are atomic (temp file + rename), so the file is
never half-written. The HF token is never part of it: only chosen config fields are copied.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from .config import Config

SCHEMA_VERSION = 1


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _make_run_id(scenario_name: str) -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    safe = "".join(c if c.isalnum() or c in "-_" else "-" for c in scenario_name)[:40] or "run"
    return f"{stamp}-{safe}-{secrets.token_hex(2)}"


class Transcript:
    def __init__(self, runs_dir: str | Path, cfg: Config, scenario_name: str, scenario_text: str,
                 run_id: str | None = None):
        self.runs_dir = Path(runs_dir)
        self.run_id = run_id or _make_run_id(scenario_name)
        self.path = self.runs_dir / f"{self.run_id}.json"
        self._t0 = time.monotonic()
        self._steps: dict[int, dict[str, Any]] = {}
        self.data: dict[str, Any] = {
            "schema_version": SCHEMA_VERSION,
            "run_id": self.run_id,
            "scenario": {"name": scenario_name, "text": scenario_text},
            "model": cfg.model,
            "llm_base_url": cfg.llm_base_url,
            "target": cfg.target_base_url,
            "user_agent": None,           # the HTTP tool's User-Agent (v0.7: carries the run id)
            "limits": {"max_steps": cfg.max_steps, "max_total_tokens": cfg.max_total_tokens,
                       "max_cost_usd": cfg.max_cost_usd, "max_request_seconds": cfg.max_request_seconds},
            "prices_usd_per_mtok": {"input": cfg.price_input_per_mtok, "output": cfg.price_output_per_mtok},
            "started_at": _now_iso(),
            "finished_at": None,
            "duration_s": None,
            "stop_reason": None,          # stays None if the run never finished (crash, Ctrl+C)
            "final_text": None,
            "totals": None,
            "steps": [],
        }
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self.write()

    def record_user_agent(self, user_agent: str) -> None:
        self.data["user_agent"] = user_agent
        self.write()

    def _elapsed_ms(self) -> int:
        return int((time.monotonic() - self._t0) * 1000)

    def _step(self, n: int) -> dict[str, Any]:
        if n not in self._steps:
            self._steps[n] = {"step": n, "t_ms": self._elapsed_ms(), "reasoning": "",
                              "tool_calls": [], "usage": None, "budget": None, "http": []}
            self.data["steps"].append(self._steps[n])
        return self._steps[n]

    def on_event(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind == "llm_call":
            step = self._step(event["step"])
            step.update(reasoning=event.get("reasoning", ""), tool_calls=event.get("tool_calls", []),
                        usage=event.get("usage"), billed_cost_usd=event.get("billed_cost_usd"),
                        budget=event.get("budget"))
            self.write()
        elif kind == "http":
            entry = {k: v for k, v in event.items() if k not in ("type", "step")}
            entry["t_ms"] = self._elapsed_ms()
            self._step(event["step"])["http"].append(entry)
            self.write()
        elif kind == "text_tool_call":
            # The model wrote a request as text in this step; it was reminded, nothing was sent.
            self._step(event["step"])["text_tool_call"] = True
            self.write()
        elif kind == "no_tool_call":
            # The model answered without a tool call; it got the one reminder of the run.
            self._step(event["step"])["no_tool_call_reminder"] = True
            self.write()
        elif kind == "stop":
            self.finish(event.get("stop_reason"), event.get("final_text"), event.get("budget"))

    def finish(self, stop_reason: str | None, final_text: str | None, budget: dict | None) -> None:
        requests = [h for s in self.data["steps"] for h in s["http"]]
        billed = [s.get("billed_cost_usd") for s in self.data["steps"]]
        self.data.update(
            finished_at=_now_iso(),
            duration_s=round(self._elapsed_ms() / 1000, 3),
            stop_reason=stop_reason,
            final_text=final_text,
            totals={**(budget or {}),
                    # Sum of what the router reported as billed; None if any step lacked it.
                    "billed_cost_usd": (round(sum(billed), 6) if billed and None not in billed else None),
                    "http_requests": len(requests),
                    "text_tool_calls": sum(1 for s in self.data["steps"] if s.get("text_tool_call")),
                    "no_tool_call_reminders": sum(1 for s in self.data["steps"] if s.get("no_tool_call_reminder")),
                    "http_refused": sum(1 for h in requests if (h.get("error") or "").startswith("refused:"))},
        )
        self.write()

    def write(self) -> None:
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.path)   # atomic on the same filesystem
