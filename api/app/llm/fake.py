"""Deterministic stand-in LLM.

Used by pytest (no API key, no cost) and by `LLM_PROVIDER=offline` for UI dry runs and CI.
It is NOT used for evaluation numbers or adversarial results; those always run against a real model.

Behaviour:
- `script`: optional queue of overrides keyed by step name ("Plan", "PlanRevision",
  "ReportDraft", "tool_turn"); each value is a result object or a callable(messages) → result.
- otherwise a simple heuristic: plan every comparator check; on a failed bank check add
  verify_authorized_change; retrieval does a broad search, then a narrow one, then finishes
  citing a matching CA row (or reports a gap); the report mirrors the check results.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from types import SimpleNamespace
from typing import Any, Callable

from app.llm.base import LLMUsage, T

FAKE_USAGE = LLMUsage(input_tokens=0, output_tokens=0)


def _block(**kw: Any) -> SimpleNamespace:
    return SimpleNamespace(**kw)


def _text_of(messages: list[dict[str, Any]]) -> str:
    parts = []
    for m in messages:
        c = m["content"]
        if isinstance(c, str):
            parts.append(c)
        else:
            for b in c:
                if isinstance(b, dict):
                    parts.append(str(b.get("content") or b.get("text") or ""))
                else:
                    parts.append(str(getattr(b, "text", "") or ""))
    return "\n".join(parts)


class FakeLLM:
    model_id = "fake"

    def __init__(self, script: dict[str, list[Any]] | None = None) -> None:
        self.script: dict[str, list[Any]] = defaultdict(list, {k: list(v) for k, v in (script or {}).items()})
        self.calls: list[str] = []

    def _scripted(self, key: str, messages: list[dict[str, Any]]) -> Any | None:
        if self.script.get(key):
            item = self.script[key].pop(0)
            return item(messages) if callable(item) else item
        return None

    # ------------------------------------------------------------------ structured steps
    def parse(self, *, system: str, messages: list[dict[str, Any]], schema: type[T], effort: str | None = None) -> tuple[T, LLMUsage]:
        from app.agent import prompts

        name = schema.__name__
        self.calls.append(name)
        scripted = self._scripted(name, messages)
        if scripted is not None:
            return (scripted if isinstance(scripted, schema) else schema.model_validate(scripted)), FAKE_USAGE
        ctx = _json_payload(messages)
        if schema is prompts.Plan:
            steps = [{"kind": k, "rationale": f"Check {k.replace('_', ' ')} against the approved records."}
                     for k in ("vendor_identity", "sender_domain", "bank_account_match", "duplicate_invoice", "amount_history")]
            return prompts.Plan.model_validate({"steps": steps}), FAKE_USAGE
        if schema is prompts.PlanRevision:
            last = ctx.get("latest_result", {})
            if last.get("kind") == "bank_account_match" and last.get("outcome") == "fail":
                rev = {"reason": "The invoice pays a different account than the registry; look for an authorized change approval.",
                       "add": [{"kind": "verify_authorized_change", "rationale": "Find a CA record for the new account."}], "drop": []}
            else:
                rev = {"reason": f"{last.get('kind')} returned {last.get('outcome')}; the remaining plan still covers it.", "add": [], "drop": []}
            return prompts.PlanRevision.model_validate(rev), FAKE_USAGE
        if schema is prompts.ReportDraft:
            return prompts.ReportDraft.model_validate(_heuristic_report(ctx)), FAKE_USAGE
        if schema is prompts.SufficiencyJudgement:
            return prompts.SufficiencyJudgement.model_validate({"verdict": "sufficient", "reason": "fake"}), FAKE_USAGE
        raise NotImplementedError(f"FakeLLM has no default for {name}")

    # ------------------------------------------------------------------ tool loop
    def tool_turn(self, *, system: str, messages: list[dict[str, Any]], tools: list[dict[str, Any]], effort: str | None = None) -> tuple[Any, LLMUsage]:
        self.calls.append("tool_turn")
        scripted = self._scripted("tool_turn", messages)
        if scripted is not None:
            return scripted, FAKE_USAGE
        question = messages[0]["content"] if isinstance(messages[0]["content"], str) else _text_of(messages[:1])
        vendor = _grab(r"vendor_id:\s*(\S+)", question)
        new_last4 = _grab(r"new_account_last4:\s*(\d{4})", question)
        turn = sum(1 for m in messages if m["role"] == "assistant")
        if turn == 0:
            call = {"name": "search_records", "input": {"query": f"bank change approval {vendor}", "source": "change_approvals"}}
        elif turn == 1:
            call = {"name": "search_records", "input": {"query": f"{vendor} {new_last4}", "source": "change_approvals"}}
        else:
            results = _text_of(messages[-1:])
            match = None
            for m in re.finditer(r'<untrusted_evidence id="CA" locator="(row \d+)">\s*(.*?)\s*</untrusted_evidence>', results, re.S):
                if vendor and vendor in m.group(2) and f"new_last4: {new_last4}" in m.group(2):
                    match = m.group(1)
                    break
            if match:
                call = {"name": "finish_retrieval", "input": {"outcome": "found", "conclusion": f"Change approval for {vendor} to account ending {new_last4} found.",
                                                              "citations": [{"evidence_id": "CA", "locator": match}]}}
            else:
                call = {"name": "finish_retrieval", "input": {"outcome": "gap", "conclusion": f"No change approval for {vendor} and account ending {new_last4}.",
                                                              "citations": []}}
        block = _block(type="tool_use", id=f"toolu_fake_{turn}", name=call["name"], input=call["input"])
        return SimpleNamespace(content=[block], stop_reason="tool_use", usage=SimpleNamespace(input_tokens=0, output_tokens=0)), FAKE_USAGE


def _grab(pattern: str, text: str) -> str:
    m = re.search(pattern, text)
    return m.group(1) if m else ""


def _json_payload(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """Prompts embed a JSON block between <context> tags; the fake reads it back."""
    text = _text_of(messages)
    m = re.search(r"<context>\s*(\{.*\})\s*</context>", text, re.S)
    return json.loads(m.group(1)) if m else {}


def _heuristic_report(ctx: dict[str, Any]) -> dict[str, Any]:
    from app.agent.report import rules_report

    report = rules_report(ctx.get("check_results", []))
    report["summary"] = "Offline (deterministic) summary. " + report["summary"]
    return report


def build_fake(script: dict[str, list[Any]] | None = None) -> FakeLLM:
    return FakeLLM(script)


ScriptItem = Any | Callable[[list[dict[str, Any]]], Any]
