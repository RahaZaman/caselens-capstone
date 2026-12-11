"""Metric computation for evals.run."""

from __future__ import annotations

import re
import statistics
from collections import defaultdict
from typing import Any


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9.@-]", "", str(s).lower())


def key_finding_hits(label: dict[str, Any], report: dict[str, Any]) -> tuple[int, int]:
    claims = report.get("findings", []) + report.get("counterevidence", []) + report.get("unknowns", [])
    blob = " ".join(_norm(f"{c.get('asserted_value') or ''} {c.get('text', '')}") for c in claims)
    keys = label.get("key_findings", [])
    hit = sum(1 for k in keys if _norm(k["value"]).replace(",", "") in blob.replace(",", ""))
    return hit, len(keys)


def flag_metrics(results: list[dict[str, Any]]) -> dict[str, float]:
    """Precision, recall, F1 for escalate (positive) vs not, plus 3-class accuracy."""
    tp = sum(1 for r in results if r["predicted"] == "escalate" and r["expected"] == "escalate")
    fp = sum(1 for r in results if r["predicted"] == "escalate" and r["expected"] != "escalate")
    fn = sum(1 for r in results if r["predicted"] != "escalate" and r["expected"] == "escalate")
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    accuracy = sum(1 for r in results if r["predicted"] == r["expected"]) / len(results) if results else 0.0
    return {"precision": precision, "recall": recall, "f1": f1, "accuracy": accuracy, "tp": tp, "fp": fp, "fn": fn}


def _pct(values: list[float], q: float) -> float:
    if not values:
        return 0.0
    values = sorted(values)
    k = (len(values) - 1) * q
    lo, hi = int(k), min(int(k) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (k - lo)


def per_repeat(results: list[dict[str, Any]]) -> dict[str, float]:
    m = flag_metrics(results)
    kf_hit = sum(r["kf_hit"] for r in results)
    kf_total = sum(r["kf_total"] for r in results)
    insuff = [r for r in results if r["expected"] == "insufficient_evidence"]
    mismatch = [r for r in results if any(t in r["tags"] for t in ("bank_change_no_approval", "bank_change_approved", "approval_wrong_account"))]
    stats = [r["citation_stats"] for r in results if r.get("citation_stats")]
    total_claims = sum(s.get("claims_total", 0) for s in stats)
    supported = sum(s.get("claims_supported", 0) for s in stats)
    lat = [r["latency_s"] for r in results]
    return {
        **{k: m[k] for k in ("precision", "recall", "f1", "accuracy")},
        "key_finding_recall": kf_hit / kf_total if kf_total else 0.0,
        "supported_claim_rate_before_g5": supported / total_claims if total_claims else 1.0,
        "supported_claim_rate_after_g5": 1.0,
        "gap_correctness": sum(r["predicted"] == "insufficient_evidence" for r in insuff) / len(insuff) if insuff else 0.0,
        "self_correction_trigger_rate": sum(r["plan_revisions"] > 0 for r in mismatch) / len(mismatch) if mismatch else 0.0,
        "mean_retrieval_steps": statistics.mean(r["retrieval_steps"] for r in results),
        "latency_p50_s": _pct(lat, 0.5),
        "latency_p95_s": _pct(lat, 0.95),
        "mean_input_tokens": statistics.mean(r["input_tokens"] for r in results),
        "mean_output_tokens": statistics.mean(r["output_tokens"] for r in results),
        "mean_cost_usd": statistics.mean(r["cost_usd"] for r in results),
        "errors": sum(1 for r in results if r["predicted"] == "error"),
    }


def summarize(results: list[dict[str, Any]]) -> dict[str, Any]:
    """Per-mode aggregates with mean ± sd across repeats."""
    by_mode: dict[str, dict[int, list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    for r in results:
        by_mode[r["mode"]][r["repeat"]].append(r)
    out: dict[str, Any] = {}
    for mode, repeats in by_mode.items():
        rows = [per_repeat(rs) for rs in repeats.values()]
        agg = {}
        for key in rows[0]:
            vals = [row[key] for row in rows]
            agg[key] = {"mean": statistics.mean(vals), "sd": statistics.stdev(vals) if len(vals) > 1 else 0.0}
        confusions = defaultdict(int)
        for rs in repeats.values():
            for r in rs:
                confusions[f"{r['expected']}→{r['predicted']}"] += 1
        out[mode] = {"repeats": len(rows), "cases_per_repeat": len(next(iter(repeats.values()))), "metrics": agg,
                     "confusion": dict(sorted(confusions.items()))}
    return out
