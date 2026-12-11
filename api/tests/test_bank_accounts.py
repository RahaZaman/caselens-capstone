"""Every bank account in the evidence is checked, and an unreadable one never clears an invoice."""

import pytest

from app.agent.checks import bank_account_match
from app.guardrails.inert import make_inert
from app.ingest.patterns import account_last4s
from app.policy.rules import minimum_risk, validate_approval_citations

IBAN = "GB29NWBK60161331922388"


def facts(*accounts, vendor="V-1003"):
    """accounts: (kind, last4) pairs. V-1003 is registered with 1937; V-1008 with 3175 (CA-009 → 3618, CA-011 → 9995)."""
    out = [{"evidence_id": "E1", "kind": "pdf", "name": "vendor_id", "value": vendor, "locator": "p.1"}]
    return out + [{"evidence_id": f"E{i}", "kind": k, "name": "bank_account_last4", "value": v, "locator": "p.1"}
                  for i, (k, v) in enumerate(accounts, 2)]


def risk(f):
    return minimum_risk([{"kind": "vendor_identity", "outcome": "pass"}, bank_account_match("C1", f)])


def test_parser_keeps_every_account_and_reads_ibans():
    assert account_last4s("Account ending 1937\nRemit all payments to account ending 2388") == ["1937", "2388"]
    assert account_last4s(f"Remit to IBAN: {IBAN}") == ["2388"]
    assert account_last4s("Remit to IBAN: GB29 NWBK 6016 1331 9223 88") == ["2388"]
    assert account_last4s("Invoice INV-21235 for USD 2,424.35 dated 2026-12-01") == []


def test_iban_is_masked():
    assert make_inert(f"IBAN {IBAN}") == "IBAN ****2388"


@pytest.mark.parametrize("accounts", [
    [("pdf", "1937"), ("pdf", "2388")],                   # second account, or second invoice
    [("pdf", "1937"), ("eml", "1937"), ("eml", "2388")],  # second account in the email
    [("pdf", "1937"), ("eml", "2388")],
])
def test_any_mismatch_escalates(client, accounts):
    f = facts(*accounts)
    assert bank_account_match("C1", f)["outcome"] == "fail"
    assert risk(f) == "escalate"


def test_no_readable_account_is_never_cleared(client):
    assert risk(facts()) == "insufficient_evidence"
    assert risk(facts(("pdf", "1937"))) == "no_action"


def test_one_approval_does_not_cover_a_second_account(client):
    approved = [{"evidence_id": "CA", "locator": "row 12"}]  # CA-011 → 9995
    assert validate_approval_citations(facts(("pdf", "9995"), vendor="V-1008"), approved)[0] == "pass"
    outcome, detail, _ = validate_approval_citations(facts(("pdf", "9995"), ("pdf", "2388"), vendor="V-1008"), approved)
    assert outcome == "fail" and "2388" in detail
