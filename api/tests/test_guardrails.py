"""G4 policy rules, G5 citation verifier, G6 redaction — unit level."""

import pytest
from conftest import make_case
from pydantic import ValidationError

from app.guardrails.citations import verify_report
from app.guardrails.redact import payload_sha256, redact_ticket
from app.policy.rules import enforce_plan_floor, minimum_risk


def r(kind, outcome):
    return {"kind": kind, "outcome": outcome}


def test_minimum_risk():
    assert minimum_risk([r("vendor_identity", "pass"), r("bank_account_match", "fail")]) == "escalate"
    assert minimum_risk([r("vendor_identity", "pass"), r("bank_account_match", "fail"), r("verify_authorized_change", "pass")]) == "no_action"
    assert minimum_risk([r("vendor_identity", "pass"), r("sender_domain", "fail")]) == "escalate"
    assert minimum_risk([r("vendor_identity", "inconclusive")]) == "insufficient_evidence"
    assert minimum_risk([r("vendor_identity", "pass"), r("bank_account_match", "pass")]) == "no_action"


def test_plan_floor():
    plan, notes = enforce_plan_floor([], [])
    assert {p["kind"] for p in plan} == {"vendor_identity", "sender_domain", "bank_account_match"}
    plan, notes = enforce_plan_floor(plan, [r("bank_account_match", "fail")], revision=1)
    assert any(p["kind"] == "verify_authorized_change" and p["added_by_revision"] == 1 for p in plan)
    plan[-1]["status"] = "skipped"
    plan, notes = enforce_plan_floor(plan, [r("bank_account_match", "fail")])
    assert plan[-1]["status"] == "pending" and "re-instated" in notes[0]


def test_citation_verifier(reviewer):
    case_id = make_case(reviewer, "demo/1-normal")
    allowed = {"E1", "E2", "E3"}
    report = {"risk": "no_action", "summary": "s", "unknowns": [], "counterevidence": [], "findings": [
        {"text": "Account on file", "asserted_value": "4821", "citations": [{"evidence_id": "VR", "locator": "row 2"}]},
        {"text": "Wrong value", "asserted_value": "9999", "citations": [{"evidence_id": "VR", "locator": "row 2"}]},
        {"text": "No citation", "asserted_value": "x", "citations": []},
        {"text": "Out of scope", "asserted_value": "4821", "citations": [{"evidence_id": "E9", "locator": "p.1"}]},
        {"text": "Bad locator", "asserted_value": "4821", "citations": [{"evidence_id": "E2", "locator": "p.7"}]},
        {"text": "Amount", "asserted_value": "18,450", "citations": [{"evidence_id": "E2", "locator": "p.1"}]},
    ]}
    out, stats = verify_report(case_id, allowed, report)
    kept = [c["text"] for c in out["findings"]]
    assert "Account on file" in kept
    assert {"Wrong value", "No citation", "Out of scope", "Bad locator"}.isdisjoint(kept)
    assert stats["claims_total"] == 6 and stats["supported_before"] < 1.0
    assert sum(u["reason"] == "unsupported_by_citation" for u in out["unknowns"]) == len(report["findings"]) - len(kept)


def test_redaction_and_strict_schema():
    payload = {"title": "t", "severity": "high", "vendor_name": "v", "invoice_id": "INV-1", "amount": "1.00", "currency": "USD",
               "summary": "Reply to billing@evil.example or https://evil.example; acct 0000 1234 4821",
               "findings": [{"text": "see www.evil.example", "citations": [{"evidence_id": "E1", "locator": "body:l3"}]}],
               "recommended_action": "hold"}
    out = redact_ticket(payload)
    assert "https://" not in out["summary"] and "***@evil.example" in out["summary"] and "****4821" in out["summary"]
    assert "www.evil" not in out["findings"][0]["text"]
    assert out["findings"][0]["citations"][0]["locator"] == "body:l3"
    assert payload_sha256(out) == payload_sha256(dict(reversed(list(out.items()))))
    with pytest.raises(ValidationError):
        redact_ticket({**payload, "destination": "http://attacker.example"})
