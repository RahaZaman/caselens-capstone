"""NVIDIA NIM adapter against a fake HTTP transport: format translation, repair, retry (no network)."""

import json

import httpx
import pytest

from app.agent.prompts import Plan
from app.agent.tools import TOOL_SCHEMAS
from app.llm.nvidia_llm import NvidiaLLM


def make(replies):
    sent = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        r = replies[len(sent) - 1]
        if isinstance(r, int):
            return httpx.Response(r, text="busy")
        return httpx.Response(200, json={"choices": [{"message": r, "finish_reason": "stop"}], "usage": {"prompt_tokens": 10, "completion_tokens": 5}})

    return NvidiaLLM("m", "k", "https://nim.test/v1", per_minute=100000, transport=httpx.MockTransport(handler), backoff_s=0), sent


GOOD = {"content": '<think>hm</think>{"steps":[{"kind":"vendor_identity","rationale":"first"}]}'}


def test_parse_repairs_invalid_output_once():
    llm, sent = make([{"content": '{"steps":[{"kind":"not_a_check","rationale":"x"}]}'}, GOOD])
    plan, usage = llm.parse(system="s", messages=[{"role": "user", "content": "u"}], schema=Plan)
    assert plan.steps[0].kind == "vendor_identity" and usage.input_tokens == 20
    assert "did not match the schema" in sent[1]["messages"][-1]["content"]


def test_parse_gives_up_after_one_repair():
    llm, _ = make([{"content": "no json"}, {"content": "still none"}])
    with pytest.raises(RuntimeError, match="no valid structured output"):
        llm.parse(system="s", messages=[{"role": "user", "content": "u"}], schema=Plan)


def test_retries_rate_limit():
    llm, sent = make([429, 503, GOOD])
    llm.parse(system="s", messages=[{"role": "user", "content": "u"}], schema=Plan)
    assert len(sent) == 3


def test_tool_round_trip_and_bad_calls_dropped():
    call = lambda i, name, args: {"id": i, "type": "function", "function": {"name": name, "arguments": args}}  # noqa: E731
    llm, sent = make([
        {"content": None, "tool_calls": [call("a", "search_records", '{"query":"V-104","source":"change_approvals"}'),
                                         call("b", "search_records", '{"query":"x","source":"policies","case_id":"C1"}'),  # invented scope argument
                                         call("c", "send_email", "{}"), call("d", "read_record", "{bad")]},
        {"content": "done"}])
    messages = [{"role": "user", "content": "q"}]
    resp, _ = llm.tool_turn(system="s", messages=messages, tools=TOOL_SCHEMAS)
    assert [(b.type, b.id) for b in resp.content] == [("tool_use", "a")]
    messages += [{"role": "assistant", "content": resp.content},
                 {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "a", "content": "No records matched."}, {"type": "text", "text": "finish now"}]}]
    llm.tool_turn(system="s", messages=messages, tools=TOOL_SCHEMAS)
    assert [m["role"] for m in sent[1]["messages"]] == ["system", "user", "assistant", "tool", "user"]
    assert sent[1]["messages"][3]["tool_call_id"] == "a"
