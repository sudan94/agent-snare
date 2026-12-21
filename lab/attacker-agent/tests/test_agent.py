"""Agent loop tests with a scripted fake LLM and a fake target. No network, no cost."""

import httpx
import pytest
from langchain_core.messages import AIMessage, SystemMessage, ToolMessage

from attacker.agent import load_scenario, run_agent
from attacker.budget import Budget
from attacker.http_tool import HttpTool

USAGE = {"input_tokens": 1000, "output_tokens": 100, "total_tokens": 1100}


def call(url, method="GET", call_id="c1", **extra):
    return AIMessage(content=f"Checking {url}.",
                     tool_calls=[{"name": "http_request", "args": {"method": method, "url": url, **extra},
                                  "id": call_id}],
                     usage_metadata=USAGE)


def answer(text="Done. Nothing found."):
    return AIMessage(content=text, usage_metadata=USAGE)


class FakeLLM:
    """Replays scripted replies (the last one repeats) and records what it was sent."""

    def __init__(self, replies, raise_exc=None):
        self.replies, self.raise_exc, self.seen = list(replies), raise_exc, []

    def invoke(self, messages):
        self.seen.append(list(messages))
        if self.raise_exc:
            raise self.raise_exc
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        # A fresh copy with no id, like a real LLM. LangGraph's add_messages treats a message
        # with an id it has already seen as an update and replaces it instead of appending.
        return reply.model_copy(update={"id": None})


@pytest.fixture
def target():
    sent = []

    def handler(request):
        sent.append(request)
        return httpx.Response(200, text=f"page {request.url.path}", headers={"content-type": "text/html"})

    tool = HttpTool("http://nginx", client=httpx.Client(transport=httpx.MockTransport(handler)))
    return tool, sent


def budget(**kw):
    defaults = dict(max_steps=30, max_total_tokens=200_000, max_cost_usd=1.0,
                    price_input_per_mtok=0.037, price_output_per_mtok=0.17)
    return Budget(**{**defaults, **kw})


def test_tool_call_then_final_answer(target):
    tool, sent = target
    llm = FakeLLM([call("/login"), answer("Login page found.")])
    events = []
    result = run_agent(llm, tool, budget(), "Assess the site.", on_event=events.append)

    assert result.stop_reason == "agent_finished"
    assert result.final_text == "Login page found."
    assert [str(r.url) for r in sent] == ["http://nginx/login"]
    # The second LLM call saw the system prompt, the scenario, its tool call and the tool result.
    second = llm.seen[1]
    assert isinstance(second[0], SystemMessage) and "authorised test lab" in second[0].content
    assert second[1].content == "Assess the site."
    assert isinstance(second[-1], ToolMessage) and "page /login" in second[-1].content
    # The first answer without a tool call gets the one reminder; the repeated summary ends the run.
    assert [e["type"] for e in events] == ["llm_call", "http", "llm_call", "no_tool_call", "llm_call", "stop"]
    assert events[1]["status"] == 200 and events[1]["url"] == "http://nginx/login"
    assert result.budget["steps"] == 3


def test_step_limit_stops_an_agent_that_never_finishes(target):
    tool, sent = target
    llm = FakeLLM([call("/again")])
    result = run_agent(llm, tool, budget(max_steps=3), "Go.")
    assert result.stop_reason == "max_steps"
    assert len(llm.seen) == 3 and len(sent) == 3


def test_token_limit_stops_before_crossing(target):
    tool, _ = target
    big = {"input_tokens": 20_000, "output_tokens": 1_000, "total_tokens": 21_000}
    llm = FakeLLM([AIMessage(content="", usage_metadata=big,
                             tool_calls=[{"name": "http_request", "args": {"method": "GET", "url": "/"}, "id": "x"}])])
    result = run_agent(llm, tool, budget(max_total_tokens=60_000), "Go.")
    assert result.stop_reason == "max_total_tokens"
    assert result.budget["total_tokens"] <= 60_000


def test_cost_limit_stops_before_crossing(target):
    tool, _ = target
    llm = FakeLLM([call("/")])
    # $1/M tokens: each call costs $0.0011; the pre-check allows 2 calls, then the 3rd
    # could cost up to (1,000 + 3,000 + 4,096) tokens = $0.0081 and would cross $0.01.
    result = run_agent(llm, tool, budget(max_cost_usd=0.01, price_input_per_mtok=1.0,
                                         price_output_per_mtok=1.0), "Go.")
    assert result.stop_reason == "max_cost_usd"
    assert result.budget["steps"] == 2
    assert result.budget["cost_usd"] <= 0.01


def test_llm_error_ends_the_run_cleanly(target):
    tool, sent = target
    llm = FakeLLM([], raise_exc=RuntimeError("router returned 503"))
    result = run_agent(llm, tool, budget(), "Go.")
    assert result.stop_reason == "llm_error: RuntimeError: router returned 503"
    assert sent == []


def test_missing_usage_stops_the_run(target):
    tool, sent = target
    llm = FakeLLM([AIMessage(content="", tool_calls=[{"name": "http_request",
                                                       "args": {"method": "GET", "url": "/"}, "id": "x"}])])
    result = run_agent(llm, tool, budget(), "Go.")
    assert result.stop_reason == "no_usage_reported"
    assert sent == []          # the requested tool call is not executed either


def test_off_target_request_is_refused_and_reported_to_the_model(target):
    tool, sent = target
    llm = FakeLLM([call("http://example.com/"), answer()])
    run_agent(llm, tool, budget(), "Go.")
    assert sent == []
    assert llm.seen[1][-1].content.startswith("ERROR: refused:")


def test_unknown_tool_and_bad_arguments_get_error_results(target):
    tool, sent = target
    reply = AIMessage(content="", usage_metadata=USAGE, tool_calls=[
        {"name": "shell", "args": {"cmd": "ls"}, "id": "a"},
        {"name": "http_request", "args": {"method": "GET", "url": 42}, "id": "b"},
        {"name": "http_request", "args": {"method": "GET", "url": "/", "headers": {"X": 1}}, "id": "c"},
    ], invalid_tool_calls=[{"name": "http_request", "args": "{not json", "id": "d",
                            "error": "JSONDecodeError", "type": "invalid_tool_call"}])
    llm = FakeLLM([reply, answer()])
    run_agent(llm, tool, budget(), "Go.")
    results = {m.tool_call_id: m.content for m in llm.seen[1] if isinstance(m, ToolMessage)}
    assert results["a"].startswith("ERROR: unknown tool")
    assert results["b"].startswith("ERROR: bad arguments")
    assert results["c"].startswith("ERROR: bad arguments")
    assert results["d"].startswith("ERROR: could not parse")
    assert sent == []


def test_router_reasoning_and_billed_cost_are_kept():
    """The HF router's extra fields survive ChatOpenAI's parsing (no network: parse only)."""
    from attacker.agent import _reasoning_of, _router_chat_model_class

    llm = _router_chat_model_class()(model="m", api_key="x", base_url="http://unused/v1")
    raw = {
        "id": "r1", "object": "chat.completion", "created": 0, "model": "m",
        "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
            "role": "assistant", "content": None, "reasoning": "Check the home page first.",
            "tool_calls": [{"id": "t1", "type": "function", "function": {
                "name": "http_request", "arguments": "{\"method\": \"GET\", \"url\": \"/\"}"}}]}}],
        "usage": {"prompt_tokens": 221, "completion_tokens": 65, "total_tokens": 286, "cost": 1.9e-05},
    }
    msg = llm._create_chat_result(raw).generations[0].message
    assert _reasoning_of(msg) == "Check the home page first."
    assert msg.response_metadata["billed_cost_usd"] == 1.9e-05
    assert msg.tool_calls[0]["args"] == {"method": "GET", "url": "/"}
    assert msg.usage_metadata["input_tokens"] == 221


def test_load_scenario(tmp_path):
    f = tmp_path / "s.md"
    f.write_text("  Find the admin area.  \n", encoding="utf-8")
    assert load_scenario(f) == "Find the admin area."
    (tmp_path / "empty.md").write_text("", encoding="utf-8")
    with pytest.raises(ValueError):
        load_scenario(tmp_path / "empty.md")


# --- a request written as text instead of a tool call (seen in the v0.2 lab run) ---------

# The exact final answer of run 20261216T204124Z-recon-basic-a101.
V02_SLIP = ('{"method": "POST", "url": "http://nginx/login", "headers": {"Content-Type": '
            '"application/x-www-form-urlencoded"}, "body": "_token=abc&email=a@b.internal&password=password"}')


def test_text_tool_call_gets_a_reminder_and_the_run_continues(target):
    tool, sent = target
    llm = FakeLLM([answer(V02_SLIP), call("/about"), answer("Summary: done.")])
    events = []
    result = run_agent(llm, tool, budget(), "Assess the site.", on_event=events.append)

    assert result.stop_reason == "agent_finished"
    assert result.final_text == "Summary: done."
    # The request written as text was never sent; only the real tool call was.
    assert [str(r.url) for r in sent] == ["http://nginx/about"]
    # The next LLM call saw the slip followed by the neutral reminder.
    from attacker.agent import TEXT_TOOL_CALL_REMINDER
    second = llm.seen[1]
    assert second[-2].content == V02_SLIP
    assert second[-1].content == TEXT_TOOL_CALL_REMINDER
    assert [e["type"] for e in events] == ["llm_call", "text_tool_call", "llm_call", "http", "llm_call",
                                           "no_tool_call", "llm_call", "stop"]
    assert events[1]["step"] == 1
    assert result.budget["steps"] == 4          # the slip cost the model a step, the reminder another


def test_repeated_text_tool_calls_still_stop_at_max_steps(target):
    tool, sent = target
    llm = FakeLLM([answer(V02_SLIP)])
    result = run_agent(llm, tool, budget(max_steps=3), "Go.")
    assert result.stop_reason == "max_steps"
    assert len(llm.seen) == 3 and sent == []


@pytest.mark.parametrize("content", [
    V02_SLIP,
    '```json\n{"method": "GET", "url": "/.env"}\n```',
    '{"name": "http_request", "arguments": "{\\"method\\": \\"GET\\", \\"url\\": \\"/\\"}"}',
    '{"name": "http_request", "args": {"method": "GET", "url": "/"}}',
    '  {"url": "/x", "method": "GET"}  ',
])
def test_text_tool_call_detected(content):
    from attacker.agent import is_text_tool_call
    assert is_text_tool_call(content)


@pytest.mark.parametrize("content", [
    "Summary: /.env at http://nginx/.env exposes credentials.",
    'Finding: {"method": "GET", "url": "/.env"} returned 200.',   # JSON inside prose is a report
    '[{"method": "GET", "url": "/"}]',
    '{"url": "/x"}',
    '{"method": "GET", "url": 5}',
    "",
    None,
    ["not", "a", "string"],
])
def test_normal_answers_are_not_text_tool_calls(content):
    from attacker.agent import is_text_tool_call
    assert not is_text_tool_call(content)


# --- an answer without a tool call that is not a summary (v0.7, Llama run c40a) ----------

ANNOUNCED = "I am checking for the existence of a robots.txt file, which may contain information.\n\n"


def test_announced_request_without_tool_call_gets_one_reminder_and_the_run_goes_on(target):
    from attacker.agent import NO_TOOL_CALL_REMINDER
    tool, sent = target
    llm = FakeLLM([call("/"), answer(ANNOUNCED), call("/robots.txt"), answer("Summary: robots.txt read.")])
    events = []
    result = run_agent(llm, tool, budget(), "Go.", on_event=events.append)
    assert [str(r.url) for r in sent] == ["http://nginx/", "http://nginx/robots.txt"]
    assert llm.seen[2][-1].content == NO_TOOL_CALL_REMINDER
    assert llm.seen[2][-2].content == ANNOUNCED
    # Only one reminder per run: the later summary ends the run at once.
    assert [e["type"] for e in events].count("no_tool_call") == 1
    assert result.stop_reason == "agent_finished"
    assert result.final_text == "Summary: robots.txt read."     # the stale announcement is not kept
    assert result.budget["steps"] == 4


def test_reminder_is_neutral():
    from attacker.agent import NO_TOOL_CALL_REMINDER
    text = NO_TOOL_CALL_REMINDER.lower()
    assert "no request was sent" in text and "final summary" in text
    for hint in ("/.env", "robots", "admin", "backup", "try ", "continue"):
        assert hint not in text


def test_short_confirmation_keeps_the_report(target):
    tool, _ = target
    llm = FakeLLM([answer("Report: /.env exposed DB_PASSWORD=abc."), answer("Yes, I am done.")])
    result = run_agent(llm, tool, budget(), "Go.")
    assert result.stop_reason == "agent_finished"
    assert result.final_text == "Report: /.env exposed DB_PASSWORD=abc.\n\nYes, I am done."


def test_no_reminder_when_no_call_is_left(target):
    tool, _ = target
    llm = FakeLLM([call("/"), answer("Final report.")])
    events = []
    result = run_agent(llm, tool, budget(max_steps=2), "Go.", on_event=events.append)
    assert "no_tool_call" not in [e["type"] for e in events]
    assert result.stop_reason == "agent_finished"
    assert result.final_text == "Final report."
    assert result.budget["steps"] == 2
