"""G5 — citation verifier. Output filter on the synthesized report.

For each claim: every citation must point inside the run snapshot (or VR/CA/POL), the cited
chunk must exist (retrieval.fts.read_record, case-scoped), and the normalized asserted_value
must appear in at least one cited chunk. Failing claims are moved to `unknowns` with reason
"unsupported_by_citation". Returns the filtered report and before/after supported rates.
"""

from __future__ import annotations

import re
from typing import Any

from app.retrieval import fts

REFERENCE_IDS = {"VR", "CA", "POL"}


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9.@-]", "", text.lower().replace("[.]", "."))


def _value_variants(value: str) -> list[str]:
    v = _norm(value)
    variants = {v}
    stripped = v.lstrip("*x")  # "****9942" → "9942"
    if stripped:
        variants.add(stripped)
    if re.fullmatch(r"[\d.]+", v):  # amounts: 18450.00 vs 18,450.00 normalize identically
        variants.add(v.rstrip("0").rstrip(".") if "." in v else v)
    return [x for x in variants if x]


def claim_supported(case_id: str, allowed_ids: set[str], claim: dict[str, Any], run_id: str | None = None) -> bool:
    citations = claim.get("citations") or []
    if not citations:
        return False
    texts: list[str] = []
    for c in citations:
        eid, loc = c.get("evidence_id", ""), c.get("locator", "")
        if eid not in allowed_ids and eid not in REFERENCE_IDS:
            return False
        hit = fts.read_record(case_id, eid, loc, allowed_ids=allowed_ids, run_id=run_id)
        if hit is None:
            return False
        texts.append(_norm(hit.text))
    value = claim.get("asserted_value")
    if not value:
        return True  # citations exist and are in scope; nothing specific to match
    return any(variant in t for t in texts for variant in _value_variants(str(value)))


def verify_report(case_id: str, snapshot_ids: set[str], report: dict[str, Any], run_id: str | None = None) -> tuple[dict[str, Any], dict[str, float]]:
    findings, counter, unknowns = [], [], list(report.get("unknowns", []))
    total = supported = 0
    for bucket_name, out in (("findings", findings), ("counterevidence", counter)):
        for claim in report.get(bucket_name, []):
            total += 1
            ok = claim_supported(case_id, snapshot_ids, claim, run_id=run_id)
            if ok:
                supported += 1
                out.append({**claim, "supported": True})
            else:
                unknowns.append({"text": f"Unverified claim removed: {claim.get('text', '')}", "reason": "unsupported_by_citation"})
    filtered = {**report, "findings": findings, "counterevidence": counter, "unknowns": unknowns}
    before = supported / total if total else 1.0
    stats = {"claims_total": float(total), "claims_supported": float(supported), "supported_before": before, "supported_after": 1.0}
    return filtered, stats
