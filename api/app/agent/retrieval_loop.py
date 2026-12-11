"""Agentic RAG loop — advanced feature #2.

Manual tool loop (tool_choice auto, works with every provider behind llm/base.py):
1. the model chooses a query + source (search_records) or a specific record (read_record)
2. results come back as inert, delimited data; the model judges whether they answer the question
3. it refines and searches again, or calls finish_retrieval(found|gap, conclusion, citations)
Bounded by settings.max_retrieval_steps search turns plus one closing turn. Ending without
finish_retrieval → explicit gap. Every query/result pair is emitted as retrieval_query /
retrieval_result events. The full assistant content (thinking blocks included) is appended
back unchanged, as the API requires for tool loops.

What the loop concludes is NOT trusted for policy: the caller re-validates cited CA rows in
policy.rules.validate_approval_citations().
"""

from __future__ import annotations

from typing import Any, Callable

from app.agent import trace
from app.agent.prompts import RETRIEVER_SYSTEM
from app.agent.tools import make_tools
from app.llm.base import LLM, LLMRefusal


def run_retrieval(*, llm: LLM, case_id: str, run_id: str, allowed_ids: set[str], question: str,
                  max_steps: int, record_usage: Callable[[str, Any], None]) -> dict[str, Any]:
    """Return {outcome: 'found'|'gap', conclusion, citations, steps, queries}."""
    schemas, handlers = make_tools(case_id, run_id, allowed_ids)
    messages: list[dict[str, Any]] = [{"role": "user", "content": question}]
    queries: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    search_turns = 0

    for turn in range(max_steps + 1):
        try:
            resp, usage = llm.tool_turn(system=RETRIEVER_SYSTEM, messages=messages, tools=schemas, effort="medium")
        except LLMRefusal as exc:
            return {"outcome": "gap", "conclusion": f"Model refused the retrieval step ({exc}).", "citations": [],
                    "steps": search_turns, "queries": queries, "reason": "refusal"}
        record_usage("retrieve", usage)
        messages.append({"role": "assistant", "content": resp.content})
        tool_uses = [b for b in resp.content if getattr(b, "type", None) == "tool_use"]
        if not tool_uses:
            break

        results: list[dict[str, Any]] = []
        for tu in tool_uses:
            args = dict(tu.input or {})
            if tu.name == "finish_retrieval":
                citations = [c for c in args.get("citations", []) if (c.get("evidence_id"), c.get("locator")) in seen]
                dropped = len(args.get("citations", [])) - len(citations)
                if dropped:
                    trace.emit(run_id, "retrieve", "guardrail",
                               f"Dropped {dropped} retrieval citation(s) to records the tools never returned", {"guardrail": "G5"})
                trace.emit(run_id, "retrieve", "retrieval_result", f"finish_retrieval: {args.get('outcome')} — {args.get('conclusion', '')}",
                           {"outcome": args.get("outcome"), "citations": citations})
                return {"outcome": args.get("outcome", "gap"), "conclusion": args.get("conclusion", ""), "citations": citations,
                        "steps": search_turns, "queries": queries}
            handler = handlers.get(tu.name)
            if handler is None:
                out = {"text": f"Unknown tool {tu.name}.", "hits": []}
            else:
                q_summary = args.get("query") or f"{args.get('evidence_id')} {args.get('locator')}"
                trace.emit(run_id, "retrieve", "retrieval_query", f"{tu.name}[{args.get('source', args.get('evidence_id', ''))}]: {q_summary}",
                           {"tool": tu.name, "args": args, "turn": turn + 1})
                out = handler(**args)
                for h in out["hits"]:
                    seen.add((h["evidence_id"], h["locator"]))
                queries.append({"tool": tu.name, "args": args, "hits": out["hits"]})
                trace.emit(run_id, "retrieve", "retrieval_result", f"{len(out['hits'])} record(s): " +
                           ", ".join(f"{h['evidence_id']} {h['locator']}" for h in out["hits"][:6]),
                           {"hits": out["hits"], "turn": turn + 1})
            results.append({"type": "tool_result", "tool_use_id": tu.id, "content": out["text"]})
        search_turns += 1
        if search_turns >= max_steps:
            results.append({"type": "text", "text": "Search budget used up. Call finish_retrieval now with what you have."})
        messages.append({"role": "user", "content": results})

    trace.emit(run_id, "retrieve", "budget", f"Retrieval ended without finish_retrieval after {search_turns} search turn(s)")
    return {"outcome": "gap", "conclusion": "Retrieval budget exhausted without a conclusion.", "citations": [],
            "steps": search_turns, "queries": queries, "reason": "budget_exhausted"}
