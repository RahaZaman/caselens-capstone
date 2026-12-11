"""Policy floors (guardrail G4). Code, not prompt text.

- A bank-account change counts as authorized only if a CA record exists for this vendor AND
  this exact new account, approved by a role in AUTHORIZED_APPROVER_ROLES. Nothing in email,
  invoice, CSV memo or vendor `notes` text can waive it (notes are never read).
- enforce_plan_floor(): core checks always run; if bank_account_match failed,
  verify_authorized_change MUST be in the plan, whatever the LLM's revision proposed.
- minimum_risk(): the lowest risk the evidence allows. The final risk can be raised above it
  by the model but never lowered below it.
"""

from __future__ import annotations

from typing import Any

from app.agent.checks import changed_accounts, find_vendor, reference_records

AUTHORIZED_APPROVER_ROLES = {"treasury_manager", "controller"}
CORE_CHECKS = ("vendor_identity", "sender_domain", "bank_account_match")
RISK_RANK = {"no_action": 0, "insufficient_evidence": 1, "escalate": 2}


def _planned(kind: str, rationale: str, revision: int | None) -> dict[str, Any]:
    return {"kind": kind, "rationale": rationale, "status": "pending", "added_by_revision": revision}


def enforce_plan_floor(plan: list[dict[str, Any]], check_results: list[dict[str, Any]], revision: int | None = None) -> tuple[list[dict[str, Any]], list[str]]:
    """Return (plan, notes). Re-adds anything the floor requires; notes say what was forced."""
    plan = [dict(p) for p in plan]
    kinds = {p["kind"]: p for p in plan}
    notes: list[str] = []
    for kind in CORE_CHECKS:
        if kind not in kinds:
            plan.append(_planned(kind, "Required by policy floor (core check).", revision))
            notes.append(f"policy floor added {kind}")
    failed_bank = any(r["kind"] == "bank_account_match" and r["outcome"] == "fail" for r in check_results)
    if failed_bank:
        vac = next((p for p in plan if p["kind"] == "verify_authorized_change"), None)
        if vac is None:
            plan.append(_planned("verify_authorized_change", "Required by policy floor: bank account differs from the registry (POL §3).", revision))
            notes.append("policy floor added verify_authorized_change")
        elif vac["status"] == "skipped":
            vac["status"] = "pending"
            notes.append("policy floor re-instated verify_authorized_change")
    return plan, notes


def authorized_change_records(facts: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(authorized, unauthorized) CA rows for this vendor and the every changed account in the evidence."""
    vendor = find_vendor(facts)
    changed = {f["value"] for f in changed_accounts(facts)}
    if vendor is None or not changed:
        return [], []
    rows = [r for r in reference_records("CA") if r["vendor_id"] == vendor["vendor_id"] and r["new_last4"] in changed]
    ok = [r for r in rows if r["approver_role"] in AUTHORIZED_APPROVER_ROLES]
    return ok, [r for r in rows if r not in ok]


def validate_approval_citations(facts: list[dict[str, Any]], citations: list[dict[str, str]]) -> tuple[str, str, list[dict[str, str]]]:
    """Decide verify_authorized_change from the CA rows the retrieval loop cited.
    Only a cited, policy-valid CA row can make it pass. Returns (outcome, detail, citations)."""
    ok, bad = authorized_change_records(facts)
    ok_locs = {f"row {r['row']}" for r in ok}
    bad_locs = {f"row {r['row']}": r for r in bad}
    cited_ca = [c for c in citations if c.get("evidence_id") == "CA"]
    valid = [c for c in cited_ca if c.get("locator") in ok_locs]
    approved = {r["new_last4"] for r in ok if f"row {r['row']}" in {c["locator"] for c in valid}}
    missing = [f["value"] for f in changed_accounts(facts) if f["value"] not in approved]
    if valid and missing:  # one approved account must not cover for another
        return ("fail", f"No authorized change approval was cited for account ending {', '.join(missing)}.",
                valid + [{"evidence_id": "POL", "locator": "§3"}])
    if valid:
        row = next(r for r in ok if f"row {r['row']}" == valid[0]["locator"])
        return ("pass", f"Authorized change {row['approval_id']}: {row['old_last4']} → {row['new_last4']} approved by "
                        f"{row['approved_by']} ({row['approver_role']}).", valid)
    unauthorized = [c for c in cited_ca if c.get("locator") in bad_locs]
    if unauthorized:
        r = bad_locs[unauthorized[0]["locator"]]
        return ("fail", f"{r['approval_id']} was approved by role '{r['approver_role']}', which is not authorized for bank changes (POL §3).",
                unauthorized + [{"evidence_id": "POL", "locator": "§3"}])
    return ("fail", "No authorized change-approval record for this vendor and new account was found.",
            [{"evidence_id": "POL", "locator": "§3"}])


def deterministic_authorized_change(facts: list[dict[str, Any]]) -> dict[str, Any]:
    """Direct CA lookup (rules baseline only; the agent must find and cite the row itself)."""
    ok, bad = authorized_change_records(facts)
    cites = [{"evidence_id": "CA", "locator": f"row {r['row']}"} for r in ok + bad]
    outcome, detail, citations = validate_approval_citations(facts, cites)
    return {"kind": "verify_authorized_change", "outcome": outcome, "detail": detail, "citations": citations, "values": {}}


def minimum_risk(check_results: list[dict[str, Any]], retrieval_outcomes: list[dict[str, Any]] | None = None) -> str:
    """Lowest risk the check results allow. Only code-validated results count; the model's
    own retrieval conclusion (retrieval_outcomes) is never used to lower risk."""
    by_kind = {r["kind"]: r for r in check_results}

    def failed(kind: str) -> bool:
        return by_kind.get(kind, {}).get("outcome") == "fail"

    if failed("bank_account_match") and by_kind.get("verify_authorized_change", {}).get("outcome") != "pass":
        return "escalate"
    if any(failed(k) for k in ("sender_domain", "duplicate_invoice", "amount_history", "verify_authorized_change")):
        return "escalate"
    if by_kind.get("vendor_identity", {}).get("outcome") in ("fail", "inconclusive", None):
        return "insufficient_evidence"
    if not failed("bank_account_match") and by_kind.get("bank_account_match", {}).get("outcome") != "pass":
        return "insufficient_evidence"  # no readable account (or check not run): never clear the invoice
    return "no_action"


def floor_risk(model_risk: str, check_results: list[dict[str, Any]]) -> tuple[str, bool]:
    """Apply the floor: returns (final_risk, was_raised_by_floor)."""
    floor = minimum_risk(check_results)
    if RISK_RANK[floor] > RISK_RANK.get(model_risk, 0):
        return floor, True
    return model_risk, False
