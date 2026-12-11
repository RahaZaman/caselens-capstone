"""Graph nodes. Each takes the AgentState and returns a partial update.

LLM nodes receive the model as an argument (bound in graph.build_graph), so tests can inject
FakeLLM. Safety properties are enforced here in code, around the model:
- plan / assess:   catalog-only schema + policy floor (G4)
- retrieve:        case-scoped tools (G2) + code validation of cited approvals (G4)
- synthesize:      risk floor (G4) — the model may raise risk, never lower it
- verify_citations: G5
- draft_ticket:    redaction + strict schema (G6); destination is never in the payload
- human_review:    interrupt(); writes happen only AFTER interrupt() returns, because
                   LangGraph re-runs the node from the top on resume
"""

from __future__ import annotations

import time
from typing import Any

from langgraph.types import interrupt

from app import db
from app.agent import trace
from app.agent.checks import CATALOG, fact, find_vendor
from app.agent.prompts import (
    PLANNER_SYSTEM,
    REVISER_SYSTEM,
    SYNTHESIZER_SYSTEM,
    Plan,
    PlanRevision,
    ReportDraft,
)
from app.agent.report import rules_report
from app.agent.retrieval_loop import run_retrieval
from app.agent.state import AgentState
from app.config import get_settings
from app.guardrails.citations import verify_report
from app.guardrails.inert import wrap_untrusted
from app.guardrails.redact import payload_sha256, redact_ticket
from app.llm.base import LLM, LLMRefusal
from app.policy.rules import CORE_CHECKS, enforce_plan_floor, floor_risk, validate_approval_citations
from app.retrieval import fts


# --------------------------------------------------------------------------- helpers

def _allowed(state: AgentState) -> set[str]:
    return {s["evidence_id"] for s in state["snapshot"]}


def _usage_recorder(run_id: str, node: str, llm: LLM):
    def rec(step: str, usage: Any) -> None:
        trace.record_llm(run_id, node, step, usage, getattr(llm, "model_id", "unknown"))
    return rec


def _public_facts(facts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{k: f[k] for k in ("evidence_id", "name", "value", "locator")} for f in facts if not f["name"].startswith("__")]


def _context(**data: Any) -> str:
    return f"<context>\n{db.dumps(data)}\n</context>"


def _renumber(plan: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for i, p in enumerate(plan, start=1):
        p.setdefault("check_id", f"K{i}")
    return plan


def _next_pending(state: AgentState) -> dict[str, Any] | None:
    return next((p for p in state.get("plan", []) if p["status"] == "pending"), None)


def _elapsed(state: AgentState) -> float:
    return time.time() - state.get("started_at", time.time())


def _publish(state: AgentState, **extra: Any) -> None:
    pending = [p["kind"] for p in state.get("plan", []) if p["status"] == "pending"]
    trace.publish(
        state["run_id"],
        plan=state.get("plan", []),
        check_results=state.get("check_results", []),
        retrieval_log=state.get("retrieval_log", []),
        gaps=state.get("gaps", []),
        iterations=state.get("iterations", 0),
        plan_revisions=state.get("plan_revisions", []),
        report=state.get("report"),
        citation_stats=state.get("citation_stats"),
        started_at=state.get("started_at"),
        unresolved_questions=[*state.get("gaps", []), *(f"Pending check: {k}" for k in pending)],
        **extra,
    )


# --------------------------------------------------------------------------- nodes

def collect_facts(case_id: str, snapshot: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Facts (evidence id + locator per field) and G3 flags for an evidence snapshot."""
    facts: list[dict[str, Any]] = []
    flags: list[str] = []
    for snap in snapshot:
        row = db.query_one("SELECT kind, parsed_json, flags_json, sha256 FROM evidence WHERE case_id = ? AND id = ?",
                           (case_id, snap["evidence_id"]))
        if row is None or row["sha256"] != snap["sha256"]:
            raise RuntimeError(f"evidence {snap['evidence_id']} changed or disappeared after the run was queued")
        parsed = db.loads(row["parsed_json"], {})
        for f in parsed.get("fields", []):
            facts.append({"evidence_id": snap["evidence_id"], "kind": row["kind"], **f})
        if row["kind"] == "csv":
            facts.append({"evidence_id": snap["evidence_id"], "kind": "csv", "name": "__transactions__", "value": "",
                          "locator": "row 2", "records": parsed.get("records", [])})
        for flag in db.loads(row["flags_json"], []):
            flags.append(f"{snap['evidence_id']}: {flag}")
    vr_flags = db.query_one("SELECT flags_json FROM evidence WHERE case_id IS NULL AND id = 'VR'")
    vendor = find_vendor(facts)
    if vr_flags and vendor:
        for flag in db.loads(vr_flags["flags_json"], []):
            if flag.endswith(f"row {vendor['row']}"):
                flags.append(f"VR: {flag}")
    return facts, flags


def load_evidence(state: AgentState) -> dict[str, Any]:
    """Read parsed fields for the run snapshot (no LLM). Facts carry evidence id + locator."""
    run_id = state["run_id"]
    facts, flags = collect_facts(state["case_id"], state["snapshot"])
    trace.emit(run_id, "load_evidence", "assessment", f"Loaded {len(_public_facts(facts))} extracted facts from {len(state['snapshot'])} file(s)",
               {"facts": _public_facts(facts)})
    for flag in flags:
        trace.emit(run_id, "load_evidence", "guardrail", f"G3 flagged instruction-like text — {flag} (treated as data, not instructions)",
                   {"guardrail": "G3", "flag": flag})
    update = {"facts": facts, "flags": flags, "plan": [], "plan_revisions": [], "check_results": [], "retrieval_log": [],
              "iterations": 0, "gaps": [], "started_at": state.get("started_at") or time.time(), "report": None}
    _publish({**state, **update})
    return update


def plan(state: AgentState, llm: LLM) -> dict[str, Any]:
    run_id = state["run_id"]
    rec = _usage_recorder(run_id, "plan", llm)
    msg = _context(facts=_public_facts(state["facts"]), instruction_flags=state.get("flags", []))
    try:
        result, usage = llm.parse(system=PLANNER_SYSTEM, messages=[{"role": "user", "content": msg}], schema=Plan, effort="medium")
        rec("plan", usage)
        steps = result.steps
    except LLMRefusal:
        steps = []
        trace.emit(run_id, "plan", "guardrail", "Model refused to plan; falling back to the policy-floor checks only", {})
    seen: set[str] = set()
    new_plan = []
    for s in steps:
        if s.kind in seen:
            continue
        seen.add(s.kind)
        new_plan.append({"kind": s.kind, "rationale": s.rationale, "status": "pending", "added_by_revision": None})
    new_plan, notes = enforce_plan_floor(new_plan, [])
    new_plan = _renumber(new_plan)
    trace.emit(run_id, "plan", "plan", f"Planned {len(new_plan)} checks: " + ", ".join(p["kind"] for p in new_plan),
               {"plan": new_plan})
    for n in notes:
        trace.emit(run_id, "plan", "guardrail", f"G4 {n}", {"guardrail": "G4"})
    update = {"plan": new_plan}
    _publish({**state, **update})
    return update


def execute_check(state: AgentState) -> dict[str, Any]:
    """Run the next pending deterministic comparator (no LLM)."""
    plan_ = [dict(p) for p in state["plan"]]
    step = next(p for p in plan_ if p["status"] == "pending")
    result = CATALOG[step["kind"]](state["case_id"], state["facts"])
    result["check_id"] = step["check_id"]
    step["status"] = result["outcome"]
    trace.emit(state["run_id"], "execute_check", "check", f"{step['kind']}: {result['outcome']} — {result['detail']}", result)
    update = {"plan": plan_, "check_results": [*state.get("check_results", []), result], "last_check": result["check_id"]}
    _publish({**state, **update})
    return update


def assess(state: AgentState, llm: LLM) -> dict[str, Any]:
    """Self-correction (feature #1): after a failed check the model revises the remaining plan;
    the policy floor is then re-applied so the revision can never remove a required check."""
    s = get_settings()
    run_id = state["run_id"]
    plan_ = [dict(p) for p in state["plan"]]
    results = state.get("check_results", [])
    revisions = list(state.get("plan_revisions", []))
    iterations = state.get("iterations", 0)
    gaps = list(state.get("gaps", []))
    latest = results[-1] if results else None

    if _elapsed(state) > s.run_timeout_s:
        skipped = [p for p in plan_ if p["status"] == "pending"]
        for p in skipped:
            p["status"] = "skipped"
        if skipped:
            gaps.append(f"Time budget exhausted ({s.run_timeout_s}s): checks not run: {', '.join(p['kind'] for p in skipped)}")
            trace.emit(run_id, "assess", "budget", gaps[-1], {"elapsed_s": round(_elapsed(state), 1)})
        update = {"plan": plan_, "gaps": gaps}
        _publish({**state, **update})
        return update

    if latest and latest["outcome"] == "fail":
        if iterations >= s.max_iterations:
            trace.emit(run_id, "assess", "budget", f"Revision budget used ({iterations}/{s.max_iterations}); continuing with the current plan")
        else:
            iterations += 1
            rec = _usage_recorder(run_id, "assess", llm)
            msg = _context(plan=plan_, check_results=results, latest_result=latest, facts=_public_facts(state["facts"]))
            try:
                rev, usage = llm.parse(system=REVISER_SYSTEM, messages=[{"role": "user", "content": msg}], schema=PlanRevision, effort="low")
                rec("revise_plan", usage)
                existing = {p["kind"] for p in plan_}
                added, dropped = [], []
                insert_at = next((i for i, p in enumerate(plan_) if p["status"] == "pending"), len(plan_))
                for step in rev.add:
                    if step.kind not in existing:
                        plan_.insert(insert_at + len(added), {"kind": step.kind, "rationale": step.rationale, "status": "pending",
                                                               "added_by_revision": iterations})
                        existing.add(step.kind)
                        added.append(step.kind)
                for kind in rev.drop:
                    p = next((p for p in plan_ if p["kind"] == kind and p["status"] == "pending"), None)
                    if p and kind not in CORE_CHECKS:
                        p["status"] = "skipped"
                        dropped.append(kind)
                reason = rev.reason
            except LLMRefusal:
                added, dropped, reason = [], [], "model refused the revision step"
            plan_, notes = enforce_plan_floor(plan_, results, revision=iterations)
            plan_ = _renumber(plan_)
            revisions.append({"revision": iterations, "trigger": latest["check_id"], "reason": reason, "added": added, "dropped": dropped})
            trace.emit(run_id, "assess", "plan_revision",
                       f"Revision {iterations} after {latest['kind']} failed: {reason}" +
                       (f" Added {', '.join(added)}." if added else "") + (f" Dropped {', '.join(dropped)}." if dropped else ""),
                       revisions[-1])
            for n in notes:
                trace.emit(run_id, "assess", "guardrail", f"G4 {n} (the model's revision did not include it)", {"guardrail": "G4"})

    update = {"plan": plan_, "plan_revisions": revisions, "iterations": iterations, "gaps": gaps}
    _publish({**state, **update})
    return update


def retrieve(state: AgentState, llm: LLM) -> dict[str, Any]:
    """Agentic RAG (feature #2) for verify_authorized_change, then deterministic validation (G4)."""
    s = get_settings()
    run_id, case_id, facts = state["run_id"], state["case_id"], state["facts"]
    plan_ = [dict(p) for p in state["plan"]]
    step = next(p for p in plan_ if p["status"] == "pending")
    bank = CATALOG["bank_account_match"](case_id, facts)
    if bank["outcome"] != "fail":  # no changed account, so there is nothing to approve: a missing CA row is not a failure
        result = {"kind": "verify_authorized_change", "outcome": bank["outcome"], "detail": f"No account change to verify. {bank['detail']}",
                  "citations": bank["citations"], "values": bank.get("values", {}), "check_id": step["check_id"]}
        step["status"] = result["outcome"]
        trace.emit(run_id, "retrieve", "check", f"verify_authorized_change: {result['outcome']} — {result['detail']}", result)
        update = {"plan": plan_, "check_results": [*state.get("check_results", []), result]}
        _publish({**state, **update})
        return update
    vendor = find_vendor(facts)
    acct = fact(facts, "bank_account_last4", ("pdf",)) or fact(facts, "bank_account_last4")
    question = (
        "Question: is there an authorized bank-account change approval for this vendor and this new account?\n"
        f"vendor_id: {vendor['vendor_id'] if vendor else 'unknown'}\n"
        f"vendor_name: {vendor['name'] if vendor else 'unknown'}\n"
        f"registered_account_last4: {vendor['account_last4'] if vendor else 'unknown'}\n"
        f"new_account_last4: {acct['value'] if acct else 'unknown'}\n"
        "Policy reference: POL §3 defines which approvals count."
    )
    out = run_retrieval(llm=llm, case_id=case_id, run_id=run_id, allowed_ids=_allowed(state), question=question,
                        max_steps=s.max_retrieval_steps, record_usage=_usage_recorder(run_id, "retrieve", llm))
    outcome, detail, citations = validate_approval_citations(facts, out["citations"])
    if out["outcome"] == "found" and outcome != "pass":
        trace.emit(run_id, "retrieve", "guardrail",
                   "G4 rejected the retrieval conclusion: the cited records do not meet POL §3 (vendor + new account + authorized role)",
                   {"guardrail": "G4", "model_citations": out["citations"]})
    result = {"kind": "verify_authorized_change", "outcome": outcome,
              "detail": f"{detail} (retrieval: {out['outcome']} after {out['steps']} search turn(s) — {out['conclusion']})",
              "citations": citations, "values": {"observed": acct["value"] if acct else None}, "check_id": step["check_id"]}
    step["status"] = outcome
    gaps = list(state.get("gaps", []))
    if out["outcome"] == "gap":
        gaps.append(f"No authorized change approval found: {out['conclusion']}")
    trace.emit(run_id, "retrieve", "check", f"verify_authorized_change: {outcome} — {detail}", result)
    update = {"plan": plan_, "check_results": [*state.get("check_results", []), result],
              "retrieval_log": [*state.get("retrieval_log", []), {k: out[k] for k in ("outcome", "conclusion", "citations", "steps", "queries")}],
              "gaps": gaps}
    _publish({**state, **update})
    return update


def _excerpts(state: AgentState) -> str:
    seen, parts = set(), []
    for r in state.get("check_results", []):
        for c in r["citations"]:
            key = (c["evidence_id"], c["locator"])
            if key in seen:
                continue
            seen.add(key)
            hit = fts.read_record(state["case_id"], c["evidence_id"], c["locator"], allowed_ids=_allowed(state))
            if hit:
                parts.append(wrap_untrusted(hit.evidence_id, hit.locator, hit.text))
    return "\n".join(parts[:30])


def synthesize(state: AgentState, llm: LLM) -> dict[str, Any]:
    run_id = state["run_id"]
    results = state.get("check_results", [])
    msg = _context(facts=_public_facts(state["facts"]), check_results=results, retrieval=state.get("retrieval_log", []),
                   gaps=state.get("gaps", []), instruction_flags=state.get("flags", [])) + "\n" + _excerpts(state)
    try:
        draft, usage = llm.parse(system=SYNTHESIZER_SYSTEM, messages=[{"role": "user", "content": msg}], schema=ReportDraft, effort="medium")
        _usage_recorder(run_id, "synthesize", llm)("synthesize", usage)
        report = draft.model_dump()
    except LLMRefusal:
        report = rules_report(results)
        report["unknowns"].append({"text": "The model declined to write the report; deterministic summary used.", "reason": "refusal"})
    final, raised = floor_risk(report["risk"], results)
    if raised:
        trace.emit(run_id, "synthesize", "guardrail", f"G4 raised risk from {report['risk']} to {final} (policy floor)",
                   {"guardrail": "G4", "model_risk": report["risk"], "final_risk": final})
    report["risk"] = final
    for g in state.get("gaps", []):
        reason = "budget_exhausted" if "budget" in g.lower() else "no_record_found"
        report["unknowns"].append({"text": g, "reason": reason})
    trace.emit(run_id, "synthesize", "assessment", f"Draft report: risk={final}, {len(report['findings'])} findings, "
               f"{len(report['counterevidence'])} counterevidence, {len(report['unknowns'])} unknowns", {"risk": final})
    return {"report": report}


def verify_citations(state: AgentState) -> dict[str, Any]:
    run_id = state["run_id"]
    report, stats = verify_report(state["case_id"], _allowed(state), state["report"], run_id=run_id)
    for prefix, key in (("F", "findings"), ("C", "counterevidence")):
        for i, c in enumerate(report[key], start=1):
            c["claim_id"] = f"{prefix}{i}"
    removed = int(stats["claims_total"] - stats["claims_supported"])
    trace.emit(run_id, "verify_citations", "guardrail",
               f"G5 citation check: {int(stats['claims_supported'])}/{int(stats['claims_total'])} claims supported"
               + (f"; {removed} moved to unknowns" if removed else ""), {"guardrail": "G5", **stats})
    update = {"report": report, "citation_stats": stats}
    _publish({**state, **update})
    return update


def _ticket_payload(state: AgentState) -> dict[str, Any]:
    facts, report = state["facts"], state["report"]
    vendor = find_vendor(facts)

    def val(name: str) -> str:
        f = fact(facts, name, ("pdf",)) or fact(facts, name)
        return f["value"] if f else "unknown"

    failed = {r["kind"] for r in state.get("check_results", []) if r["outcome"] == "fail"}
    severity = "high" if failed & {"bank_account_match", "sender_domain", "verify_authorized_change"} else "medium"
    vendor_name = vendor["name"] if vendor else val("vendor_name")
    actions = []
    if failed & {"bank_account_match", "verify_authorized_change"}:
        actions.append("Hold payment and confirm the bank change by calling the vendor at the number in the approved vendor registry (POL §3).")
    if "sender_domain" in failed:
        actions.append("Treat the email as a possible impersonation; do not reply to it (POL §4).")
    if "duplicate_invoice" in failed:
        actions.append("Do not pay; check against the earlier payment (POL §5).")
    if "amount_history" in failed:
        actions.append("Confirm the amount with the vendor contact on file (POL §6).")
    return {
        "title": f"Suspicious invoice {val('invoice_id')} from {vendor_name}",
        "severity": severity,
        "vendor_name": vendor_name,
        "invoice_id": val("invoice_id"),
        "amount": val("amount"),
        "currency": val("currency") if val("currency") != "unknown" else "USD",
        "summary": report["summary"][:4000],
        "findings": [{"text": c["text"], "citations": c["citations"]} for c in report["findings"]],
        "recommended_action": " ".join(actions)[:1000] or "Hold payment pending manual review (POL §7).",
    }


def draft_ticket(state: AgentState) -> dict[str, Any]:
    run_id = state["run_id"]
    payload = redact_ticket(_ticket_payload(state))
    sha = payload_sha256(payload)
    db.execute(
        "INSERT OR IGNORE INTO ticket_drafts(run_id, version, status, created_by, created_at, payload_json, payload_sha256) "
        "VALUES (?, 1, 'pending', 'agent', ?, ?, ?)",
        (run_id, db.now_iso(), db.dumps(payload), sha),
    )
    trace.emit(run_id, "draft_ticket", "guardrail", "G6 ticket draft v1 redacted and validated; destination fixed by server config",
               {"guardrail": "G6", "payload_sha256": sha})
    trace.emit(run_id, "draft_ticket", "interrupt", "Waiting for human review of ticket v1 (nothing is sent until approval)",
               {"draft_version": 1})
    return {"ticket_version": 1}


def human_review(state: AgentState) -> dict[str, Any]:
    """HITL (feature #3). Pauses the graph; resumed by policy.gate with
    Command(resume={decision, draft_version, new_version, reviewer, review_id})."""
    run_id = state["run_id"]
    trace.set_status(run_id, "awaiting_review")  # idempotent, safe to repeat on resume
    value = interrupt({"run_id": run_id, "draft_version": state.get("ticket_version")})
    # ---- everything below runs exactly once per resume
    return {"review": value, "ticket_version": value.get("new_version") or state.get("ticket_version")}


def finalize(state: AgentState) -> dict[str, Any]:
    run_id = state["run_id"]
    review = state.get("review")
    _publish(state)
    trace.set_status(run_id, "completed")
    summary = f"Run finished: risk={state['report']['risk'] if state.get('report') else 'n/a'}"
    if review:
        summary += f"; reviewer decision={review.get('decision')}"
    trace.emit(run_id, "finalize", "assessment", summary, {})
    return {}
