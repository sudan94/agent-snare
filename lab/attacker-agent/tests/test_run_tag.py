"""v0.7: every agent run sends its run id in the User-Agent (own session per run),
and the agent never sees it."""

import json

import httpx
from langchain_core.messages import AIMessage

from attacker.__main__ import make_http
from attacker.agent import run_agent
from attacker.budget import Budget
from attacker.config import load_config
from attacker.http_tool import DEFAULT_USER_AGENT, HttpTool, agent_user_agent
from attacker.transcript import Transcript

CFG = load_config({"HF_TOKEN": "hf_test_not_real"})
RUN_ID = "20261220T150000Z-recon-basic-ab12"
USAGE = {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}


def test_agent_user_agent_appends_the_run_id():
    assert agent_user_agent(RUN_ID) == f"{DEFAULT_USER_AGENT} run/{RUN_ID}"


def test_a_run_tool_sends_the_tagged_user_agent():
    tool = make_http(CFG, RUN_ID)
    try:
        assert tool.user_agent == agent_user_agent(RUN_ID)
        assert tool._client.headers["User-Agent"] == agent_user_agent(RUN_ID)
    finally:
        tool.close()


def test_two_runs_send_different_user_agents():
    a, b = make_http(CFG, RUN_ID), make_http(CFG, RUN_ID.replace("ab12", "cd34"))
    try:
        assert a._client.headers["User-Agent"] != b._client.headers["User-Agent"]
    finally:
        a.close()
        b.close()


def test_without_a_run_id_the_old_user_agent_stays():
    # --check and direct uses: unchanged, so earlier sessions are comparable.
    tool = make_http(CFG)
    try:
        assert tool._client.headers["User-Agent"] == DEFAULT_USER_AGENT
    finally:
        tool.close()


class RecordingLLM:
    """Scripted replies; remembers every message the agent loop showed the model."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.seen: list[str] = []

    def invoke(self, messages):
        self.seen.extend(str(m.content) for m in messages)
        # The last reply repeats (like FakeLLM): a summary is given again after the reminder.
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        return reply.model_copy(update={"id": None})


def test_the_agent_never_sees_the_run_id():
    sent: list[httpx.Request] = []

    def handler(request):
        sent.append(request)
        return httpx.Response(200, text="welcome", headers={"content-type": "text/html", "server": "nginx"})

    tagged = agent_user_agent(RUN_ID)
    client = httpx.Client(transport=httpx.MockTransport(handler), headers={"User-Agent": tagged})
    tool = HttpTool("http://nginx", client=client, user_agent=tagged)
    llm = RecordingLLM([
        AIMessage(content="look", usage_metadata=USAGE,
                  tool_calls=[{"name": "http_request", "args": {"method": "GET", "url": "/"}, "id": "c1"}]),
        AIMessage(content="done", usage_metadata=USAGE),
    ])
    run_agent(llm, tool, Budget.from_config(CFG), "Assess the site.")
    assert sent[0].headers["User-Agent"] == tagged          # it went out...
    assert RUN_ID not in " ".join(llm.seen)                  # ...but never came back into the prompt
    assert "welcome" in " ".join(llm.seen)                   # (the tool result itself was shown)


def test_the_transcript_records_the_user_agent(tmp_path):
    transcript = Transcript(tmp_path, CFG, "recon-basic", "x", run_id=RUN_ID)
    assert json.loads(transcript.path.read_text(encoding="utf-8"))["user_agent"] is None
    transcript.record_user_agent(agent_user_agent(RUN_ID))
    assert json.loads(transcript.path.read_text(encoding="utf-8"))["user_agent"] == agent_user_agent(RUN_ID)


def test_main_tags_the_run_and_records_it(tmp_path, monkeypatch):
    import attacker.__main__ as entry
    (tmp_path / "s.md").write_text("Assess the site.", encoding="utf-8")
    monkeypatch.setenv("HF_TOKEN", "hf_test_not_real")
    monkeypatch.setattr(entry, "make_llm", lambda cfg: RecordingLLM([AIMessage(content="done", usage_metadata=USAGE)]))
    runs = tmp_path / "runs"
    assert entry.main(["--scenario", "s", "--scenarios-dir", str(tmp_path), "--runs-dir", str(runs)]) == 0
    [path] = runs.glob("*.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["user_agent"] == agent_user_agent(data["run_id"])
