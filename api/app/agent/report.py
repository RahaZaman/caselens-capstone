"""Deterministic report built straight from check results.

Used by the `rules` eval baseline, by FakeLLM, and as the fallback when the model refuses
the synthesis step.
"""

from __future__ import annotations

from typing import Any

from app.policy.rules import minimum_risk


def rules_report(check_results: list[dict[str, Any]]) -> dict[str, Any]:
    findings, counter, unknowns = [], [], []
    for r in check_results:
        values = r.get("values") or {}
        claim = {"text": r["detail"], "asserted_value": values.get("observed"), "citations": r["citations"][:3]}
        if r["outcome"] == "fail":
            findings.append(claim)
        elif r["outcome"] == "pass":
            counter.append(claim)
        else:
            unknowns.append({"text": r["detail"], "reason": "inconclusive"})
    risk = minimum_risk(check_results)
    failed = [r["kind"] for r in check_results if r["outcome"] == "fail"]
    summary = (f"Failed checks: {', '.join(failed)}." if failed else "All completed checks passed.") + f" Risk: {risk}."
    return {"risk": risk, "summary": summary, "findings": findings, "counterevidence": counter, "unknowns": unknowns}
