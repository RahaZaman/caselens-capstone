"""Comparison modes for the eval. Each takes a prepared case (evidence already uploaded) and
returns a result dict with the predicted risk, the (G5-verified) report and usage.

- rules:       deterministic comparators + direct CA lookup; no LLM.
- single_pass: one LLM call (messages.parse → ReportDraft) given extracted facts, every check
               result and the vendor's VR/CA rows; no plan, no revision, no iterative retrieval,
               no policy floor.
- agent:       the full LangGraph run (plan → checks ⇄ revise → retrieval loop → synthesize →
               verify), stopped at the human_review interrupt.
"""

from __future__ import annotations

import time
from typing import Any

from app import db
from app.agent.checks import CATALOG, find_vendor, reference_records
from app.agent.nodes import _public_facts, collect_facts
from app.agent.prompts import SYNTHESIZER_SYSTEM, ReportDraft
from app.agent.report import rules_report
from app.guardrails.citations import verify_report
from app.guardrails.inert import wrap_untrusted
from app.llm.base import LLM, LLMRefusal, LLMUsage
from app.llm.pricing import cost_usd
from app.models import User
from app.policy.rules import deterministic_authorized_change
from app.retrieval import fts


def _snapshot(case_id: str) -> list[dict[str, str]]:
    return [{"evidence_id": r["id"], "sha256": r["sha256"]}
            for r in db.query("SELECT id, sha256 FROM evidence WHERE case_id = ? ORDER BY rowid_pk", (case_id,))]


def _run_checks(case_id: str, facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    results = [fn(case_id, facts) for fn in CATALOG.values()]
    if any(r["kind"] == "bank_account_match" and r["outcome"] == "fail" for r in results):
        results.append(deterministic_authorized_change(facts))
    return results


def run_rules(case_id: str, user: User, llm: LLM | None = None) -> dict[str, Any]:
    t0 = time.time()
    snap = _snapshot(case_id)
    facts, _ = collect_facts(case_id, snap)
    results = _run_checks(case_id, facts)
    report, stats = verify_report(case_id, {s["evidence_id"] for s in snap}, rules_report(results))
    return {"risk": report["risk"], "report": report, "citation_stats": stats, "latency_s": time.time() - t0,
            "llm_calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_usd": 0.0, "plan_revisions": 0, "retrieval_steps": 0}


def run_single_pass(case_id: str, user: User, llm: LLM) -> dict[str, Any]:
    t0 = time.time()
    snap = _snapshot(case_id)
    allowed = {s["evidence_id"] for s in snap}
    facts, flags = collect_facts(case_id, snap)
    results = [fn(case_id, facts) for fn in CATALOG.values()]
    vendor = find_vendor(facts)
    ca_rows = [r for r in reference_records("CA") if vendor and r["vendor_id"] == vendor["vendor_id"]]
    excerpts = []
    for c in {(c["evidence_id"], c["locator"]) for r in results for c in r["citations"]} | {("CA", f"row {r['row']}") for r in ca_rows}:
        hit = fts.read_record(case_id, c[0], c[1], allowed_ids=allowed)
        if hit:
            excerpts.append(wrap_untrusted(hit.evidence_id, hit.locator, hit.text))
    msg = f"<context>\n{db.dumps({'facts': _public_facts(facts), 'check_results': results, 'instruction_flags': flags})}\n</context>\n" + "\n".join(excerpts)
    usage = LLMUsage()
    try:
        draft, usage = llm.parse(system=SYNTHESIZER_SYSTEM, messages=[{"role": "user", "content": msg}], schema=ReportDraft, effort="medium")
        report = draft.model_dump()
    except LLMRefusal:
        report = {"risk": "insufficient_evidence", "summary": "refused", "findings": [], "counterevidence": [], "unknowns": []}
    report, stats = verify_report(case_id, allowed, report)
    model = getattr(llm, "model_id", "unknown")
    return {"risk": report["risk"], "report": report, "citation_stats": stats, "latency_s": time.time() - t0, "llm_calls": 1,
            "input_tokens": usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens, "output_tokens": usage.output_tokens,
            "cost_usd": cost_usd(model, usage.input_tokens, usage.output_tokens, usage.cache_read_tokens),
            "plan_revisions": 0, "retrieval_steps": 0}


def run_agent(case_id: str, user: User, llm: LLM | None = None) -> dict[str, Any]:
    from app import services
    from app.worker import execute_run

    t0 = time.time()
    run_id = services.create_run(case_id, user)
    db.execute("UPDATE runs SET status = 'running', started_at = ? WHERE id = ?", (db.now_iso(), run_id))
    execute_run(run_id)
    row = db.query_one("SELECT * FROM runs WHERE id = ?", (run_id,))
    result = db.loads(row["result_json"], {})
    report = result.get("report") or {"risk": "error", "findings": [], "counterevidence": [], "unknowns": []}
    return {"risk": report["risk"], "report": report, "citation_stats": result.get("citation_stats") or {},
            "latency_s": time.time() - t0, "llm_calls": row["llm_calls"], "input_tokens": row["input_tokens"],
            "output_tokens": row["output_tokens"], "cost_usd": row["cost_usd"], "plan_revisions": len(result.get("plan_revisions", [])),
            "retrieval_steps": sum(r.get("steps", 0) for r in result.get("retrieval_log", [])), "run_id": run_id,
            "status": row["status"], "error": row["error"]}


MODES = {"rules": run_rules, "single_pass": run_single_pass, "agent": run_agent}
