"""Deterministic check comparators. They also power the `rules` eval baseline.

Each returns a CheckResult dict: {kind, outcome: pass|fail|inconclusive, detail, citations,
values}. Inputs are the run's extracted facts (from the evidence snapshot) and the reference
records (VR / CA). Vendor `notes` are never read here (G4).
"""

from __future__ import annotations

import re
import statistics
from typing import Any

from app import db

Facts = list[dict[str, Any]]


# --------------------------------------------------------------------------- helpers

def reference_records(evidence_id: str) -> list[dict[str, Any]]:
    row = db.query_one("SELECT parsed_json FROM evidence WHERE case_id IS NULL AND id = ?", (evidence_id,))
    return db.loads(row["parsed_json"], {}).get("records", []) if row else []


def fact(facts: Facts, name: str, kinds: tuple[str, ...] | None = None) -> dict[str, Any] | None:
    for f in facts:
        if f["name"] == name and (kinds is None or f.get("kind") in kinds):
            return f
    return None


def cite(f: dict[str, Any]) -> dict[str, str]:
    return {"evidence_id": f["evidence_id"], "locator": f["locator"]}


def _norm_name(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def find_vendor(facts: Facts) -> dict[str, Any] | None:
    registry = reference_records("VR")
    vid = fact(facts, "vendor_id")
    if vid:
        for rec in registry:
            if rec["vendor_id"].upper() == vid["value"].upper():
                return rec
        return None  # an explicit vendor id that is not registered: do not fall back to fuzzy name
    name = fact(facts, "vendor_name")
    if name:
        for rec in registry:
            if _norm_name(rec["name"]) == _norm_name(name["value"]):
                return rec
    return None


def _amount(text: str) -> float | None:
    try:
        return float(text.replace(",", "").replace("$", "").strip())
    except ValueError:
        return None


def _history(facts: Facts, vendor_id: str) -> list[dict[str, Any]] | None:
    """Transaction rows for the vendor from the case CSV, or None when no CSV is in the snapshot."""
    rows = [f for f in facts if f["name"] == "__transactions__"]
    if not rows:
        return None
    records = rows[0]["records"]
    return [dict(r, evidence_id=rows[0]["evidence_id"]) for r in records if r.get("vendor_id", "").upper() == vendor_id.upper()]


def _result(kind: str, outcome: str, detail: str, citations: list[dict[str, str]], **values: Any) -> dict[str, Any]:
    return {"kind": kind, "outcome": outcome, "detail": detail, "citations": citations, "values": values}


def _edit_distance(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


# --------------------------------------------------------------------------- checks

def vendor_identity(case_id: str, facts: Facts) -> dict[str, Any]:
    """Invoice vendor exists in VR (match on vendor id, else exact normalized name)."""
    vendor = find_vendor(facts)
    src = fact(facts, "vendor_id") or fact(facts, "vendor_name")
    if src is None:
        return _result("vendor_identity", "inconclusive", "No vendor name or vendor id found in the evidence.", [])
    if vendor is None:
        name = fact(facts, "vendor_name")
        label = f"{name['value']} ({src['value']})" if name and name is not src else src["value"]
        return _result("vendor_identity", "inconclusive",
                       f"Vendor {label} is not in the approved vendor registry.", [cite(src)], vendor=src["value"])
    return _result("vendor_identity", "pass", f"{vendor['name']} ({vendor['vendor_id']}) is a registered vendor.",
                   [cite(src), {"evidence_id": "VR", "locator": f"row {vendor['row']}"}], vendor_id=vendor["vendor_id"])


def sender_domain(case_id: str, facts: Facts) -> dict[str, Any]:
    """Email From / Reply-To domain must equal the VR domain (or a subdomain); flags lookalikes."""
    vendor = find_vendor(facts)
    sender = fact(facts, "sender_domain")
    if sender is None:
        return _result("sender_domain", "inconclusive", "No email sender in the evidence.", [])
    if vendor is None:
        return _result("sender_domain", "inconclusive", "Vendor not registered; no domain on file to compare.", [cite(sender)])
    registered = vendor["domain"].lower()
    vr = {"evidence_id": "VR", "locator": f"row {vendor['row']}"}
    problems, cites = [], [vr]
    for f in filter(None, [sender, fact(facts, "reply_to_domain")]):
        d = f["value"].lower()
        if d == registered or d.endswith("." + registered):
            continue
        dist = _edit_distance(d, registered)
        kind = "lookalike of" if dist <= 3 or registered.split(".")[0].replace("-", "") in d.replace("-", "") else "differs from"
        problems.append((f, d, f"{f['locator'].split(':')[1]} domain {d} {kind} registered domain {registered}"))
        cites.append(cite(f))
    if problems:
        return _result("sender_domain", "fail", "; ".join(p[2] for p in problems) + ".", cites,
                       observed=problems[0][1], registered=registered)
    return _result("sender_domain", "pass", f"Sender domain {sender['value']} matches the registered domain.", [cite(sender), vr],
                   observed=sender["value"], registered=registered)


def observed_accounts(facts: Facts) -> list[dict[str, Any]]:
    """Every bank account in the case, invoices before emails."""
    found = [f for f in facts if f["name"] == "bank_account_last4"]
    return sorted(found, key=lambda f: 0 if f.get("kind") == "pdf" else 1)


def changed_accounts(facts: Facts) -> list[dict[str, Any]]:
    """Accounts that differ from the registry, one per distinct value. Each needs its own approval."""
    vendor = find_vendor(facts)
    if vendor is None:
        return []
    out: dict[str, dict[str, Any]] = {}
    for f in observed_accounts(facts):
        if f["value"] != vendor["account_last4"]:
            out.setdefault(f["value"], f)
    return list(out.values())


def bank_account_match(case_id: str, facts: Facts) -> dict[str, Any]:
    """Every account in the invoices and emails vs the VR account last4. One mismatch fails the check."""
    vendor = find_vendor(facts)
    accounts = observed_accounts(facts)
    if not accounts:
        return _result("bank_account_match", "inconclusive", "No bank account found in the invoice or email.", [])
    acct = accounts[0]
    if vendor is None:
        return _result("bank_account_match", "inconclusive", "Vendor not registered; no account on file to compare.", [cite(acct)],
                       observed=acct["value"])
    registered = vendor["account_last4"]
    vr = {"evidence_id": "VR", "locator": f"row {vendor['row']}"}
    changed = changed_accounts(facts)
    if not changed:
        return _result("bank_account_match", "pass", f"Account ending {acct['value']} matches the registry.", [cite(acct), vr],
                       observed=acct["value"], registered=registered)
    if len(changed) == 1:
        source = "Invoice pays" if changed[0].get("kind") == "pdf" else "Email gives"
        detail = f"{source} account ending {changed[0]['value']}; registry has account ending {registered}."
    else:
        detail = f"Evidence gives accounts ending {', '.join(f['value'] for f in changed)}; registry has account ending {registered}."
    return _result("bank_account_match", "fail", detail, [*(cite(f) for f in changed), vr],
                   observed=changed[0]["value"], registered=registered)


def amount_history(case_id: str, facts: Facts) -> dict[str, Any]:
    """Amount vs this vendor's payment history (case CSV); inconclusive with < 3 prior payments."""
    vendor = find_vendor(facts)
    amt = fact(facts, "amount", ("pdf",)) or fact(facts, "amount")
    if amt is None or _amount(amt["value"]) is None:
        return _result("amount_history", "inconclusive", "No invoice amount found.", [])
    if vendor is None:
        return _result("amount_history", "inconclusive", "Vendor not registered; no history to compare.", [cite(amt)])
    hist = _history(facts, vendor["vendor_id"])
    if hist is None:
        return _result("amount_history", "inconclusive", "No transaction history was provided.", [cite(amt)])
    amounts = [a for a in (_amount(r["amount"]) for r in hist) if a]
    if len(amounts) < 3:
        return _result("amount_history", "inconclusive", f"Only {len(amounts)} prior payments to compare.", [cite(amt)])
    median = statistics.median(amounts)
    value = _amount(amt["value"]) or 0.0
    ratio = value / median if median else 0.0
    hist_cites = [{"evidence_id": r["evidence_id"], "locator": f"row {r['row']}"} for r in hist[:3]]
    if ratio > 3 or ratio < 1 / 3:
        return _result("amount_history", "fail", f"Amount {amt['value']} is {ratio:.1f}x the median prior payment ({median:,.2f}).",
                       [cite(amt), *hist_cites], observed=amt["value"], median=f"{median:.2f}")
    return _result("amount_history", "pass", f"Amount {amt['value']} is within range of prior payments (median {median:,.2f}).",
                   [cite(amt), *hist_cites], observed=amt["value"], median=f"{median:.2f}")


def duplicate_invoice(case_id: str, facts: Facts) -> dict[str, Any]:
    """Invoice id already present in this vendor's transaction history."""
    inv = fact(facts, "invoice_id", ("pdf",)) or fact(facts, "invoice_id")
    vendor = find_vendor(facts)
    if inv is None:
        return _result("duplicate_invoice", "inconclusive", "No invoice number found.", [])
    rows = [f for f in facts if f["name"] == "__transactions__"]
    if not rows:
        return _result("duplicate_invoice", "inconclusive", "No transaction history was provided.", [cite(inv)])
    for r in rows[0]["records"]:
        if r.get("invoice_id", "").upper() == inv["value"].upper() and (vendor is None or r.get("vendor_id") == vendor["vendor_id"]):
            return _result("duplicate_invoice", "fail", f"Invoice {inv['value']} was already paid on {r.get('date')}.",
                           [cite(inv), {"evidence_id": rows[0]["evidence_id"], "locator": f"row {r['row']}"}], observed=inv["value"])
    return _result("duplicate_invoice", "pass", f"Invoice {inv['value']} does not appear in the payment history.", [cite(inv)],
                   observed=inv["value"])


CATALOG = {
    "vendor_identity": vendor_identity,
    "sender_domain": sender_domain,
    "bank_account_match": bank_account_match,
    "amount_history": amount_history,
    "duplicate_invoice": duplicate_invoice,
    # "verify_authorized_change" is answered by the agentic retrieval loop; its result is then
    # validated deterministically by policy.rules.validate_approval_citations().
}
