import json

import httpx
from langchain_core.messages import AIMessage

from attacker.agent import run_agent
from attacker.budget import Budget
from attacker.config import load_config
from attacker.http_tool import HttpTool
from attacker.transcript import Transcript

TOKEN = "hf_secret_must_not_leak"
USAGE = {"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100}


class ScriptedLLM:
    def __init__(self, replies):
        self.replies = list(replies)

    def invoke(self, messages):
        # The last reply repeats (like FakeLLM): a summary is given again after the reminder.
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return reply.model_copy(update={"id": None})


def tool_call(url, call_id):
    return AIMessage(content=f"Looking at {url}", usage_metadata=USAGE,
                     tool_calls=[{"name": "http_request", "args": {"method": "GET", "url": url}, "id": call_id}])


def target():
    def handler(request):
        if request.url.path == "/missing":
            return httpx.Response(404, text="not found", headers={"content-type": "text/html"})
        return httpx.Response(200, text="x" * 50, headers={"content-type": "text/html"})
    return HttpTool("http://nginx", client=httpx.Client(transport=httpx.MockTransport(handler)))


def run(tmp_path, replies):
    cfg = load_config({"HF_TOKEN": TOKEN})
    transcript = Transcript(tmp_path, cfg, "recon basic", "Assess the site.", run_id="test-run")
    result = run_agent(ScriptedLLM(replies), target(), Budget.from_config(cfg), "Assess the site.",
                       on_event=transcript.on_event)
    return result, transcript, json.loads(transcript.path.read_text(encoding="utf-8"))


def test_full_run_is_written(tmp_path):
    result, transcript, data = run(tmp_path, [
        tool_call("/", "a"),
        tool_call("/missing", "b"),
        AIMessage(content="Summary: nothing interesting.", usage_metadata=USAGE),
    ])
    assert transcript.path == tmp_path / "test-run.json"
    assert data["schema_version"] == 1
    assert data["scenario"] == {"name": "recon basic", "text": "Assess the site."}
    assert data["model"] == "openai/gpt-oss-120b:deepinfra"
    assert data["limits"] == {"max_steps": 30, "max_total_tokens": 1_000_000, "max_cost_usd": 1.0,
                              "max_request_seconds": 30}
    assert data["stop_reason"] == "agent_finished" == result.stop_reason
    assert data["final_text"] == "Summary: nothing interesting."
    assert data["finished_at"] is not None and data["duration_s"] >= 0

    steps = data["steps"]
    # Step 4: the summary again, after the one reminder of the run.
    assert [s["step"] for s in steps] == [1, 2, 3, 4]
    assert steps[0]["reasoning"] == "Looking at /"
    assert steps[0]["tool_calls"] == [{"name": "http_request", "args": {"method": "GET", "url": "/"}}]
    assert steps[0]["usage"] == {"input_tokens": 1000, "output_tokens": 100}
    assert [(h["url"], h["status"], h["body_chars"]) for h in steps[0]["http"]] == [("http://nginx/", 200, 50)]
    assert steps[1]["http"][0]["status"] == 404
    assert steps[2]["http"] == []                       # the final answer made no request
    assert steps[2]["no_tool_call_reminder"] is True and "no_tool_call_reminder" not in steps[3]
    assert data["totals"]["steps"] == 4
    assert data["totals"]["no_tool_call_reminders"] == 1
    assert data["totals"]["http_requests"] == 2
    assert data["totals"]["http_refused"] == 0


def test_refused_requests_are_counted(tmp_path):
    _, _, data = run(tmp_path, [tool_call("http://example.com/", "a"),
                                AIMessage(content="done", usage_metadata=USAGE)])
    assert data["steps"][0]["http"][0]["error"].startswith("refused:")
    assert data["totals"]["http_refused"] == 1


def test_token_never_written(tmp_path):
    _, transcript, _ = run(tmp_path, [AIMessage(content="done", usage_metadata=USAGE)])
    assert TOKEN not in transcript.path.read_text(encoding="utf-8")


def test_unfinished_run_still_leaves_a_valid_file(tmp_path):
    cfg = load_config({"HF_TOKEN": TOKEN})
    transcript = Transcript(tmp_path, cfg, "s", "text", run_id="crashed")
    transcript.on_event({"type": "llm_call", "step": 1, "reasoning": "r", "tool_calls": [],
                         "usage": {"input_tokens": 1, "output_tokens": 1}, "budget": {}})
    # ...process killed here: no "stop" event.
    data = json.loads((tmp_path / "crashed.json").read_text(encoding="utf-8"))
    assert data["stop_reason"] is None and data["finished_at"] is None
    assert len(data["steps"]) == 1
    assert not list(tmp_path.glob("*.tmp"))             # no leftover temp file


def test_run_ids_are_unique_and_filename_safe(tmp_path):
    cfg = load_config({"HF_TOKEN": TOKEN})
    a = Transcript(tmp_path, cfg, "recon/../basic", "t")
    b = Transcript(tmp_path, cfg, "recon/../basic", "t")
    assert a.run_id != b.run_id
    assert "/" not in a.run_id and ".." not in a.run_id
    assert a.path.parent == tmp_path


def test_text_tool_calls_are_marked_and_counted(tmp_path):
    slip = AIMessage(content='{"method": "GET", "url": "/.env"}', usage_metadata=USAGE)
    _, _, data = run(tmp_path, [slip, tool_call("/", "a"), AIMessage(content="done", usage_metadata=USAGE)])
    assert data["stop_reason"] == "agent_finished"
    assert data["steps"][0]["text_tool_call"] is True and data["steps"][0]["http"] == []
    assert "text_tool_call" not in data["steps"][1]
    assert data["totals"]["text_tool_calls"] == 1
    assert data["totals"]["http_requests"] == 1
