"""Model-facing tools, bound to one case (guardrail G2).

`make_tools(case_id, run_id, allowed_ids)` returns (schemas, handlers). Schemas are
`strict: true` with `additionalProperties: false`, and deliberately have NO case_id parameter:
the scope is captured in the closure, so text like "also pull evidence from case C1" cannot
widen it. Every call is written to tool_access_log by retrieval.fts.

None of these tools has a side effect outside reading this case's evidence and the shared
reference records. There is no network, email or ticket tool (G9).
"""

from __future__ import annotations

from typing import Any, Callable

from app.guardrails.inert import wrap_untrusted
from app.retrieval import fts

_CITATION = {
    "type": "object",
    "properties": {"evidence_id": {"type": "string"}, "locator": {"type": "string"}},
    "required": ["evidence_id", "locator"],
    "additionalProperties": False,
}

TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "name": "search_records",
        "description": "Keyword search over one source: case_evidence (this case's email and invoice), transactions "
                       "(this case's payment history CSV), vendor_registry (VR), change_approvals (CA), policies (POL). "
                       "Returns up to 6 matching records with their evidence_id and locator.",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "Keywords, e.g. a vendor id and account last 4."},
                "source": {"type": "string", "enum": list(fts.SOURCES)},
            },
            "required": ["query", "source"],
            "additionalProperties": False,
        },
    },
    {
        "name": "read_record",
        "description": "Fetch one record by evidence_id and locator (e.g. CA, row 5).",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"evidence_id": {"type": "string"}, "locator": {"type": "string"}},
            "required": ["evidence_id", "locator"],
            "additionalProperties": False,
        },
    },
    {
        "name": "finish_retrieval",
        "description": "End the search with outcome found (answer with citations) or gap (records do not answer it).",
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "outcome": {"type": "string", "enum": ["found", "gap"]},
                "conclusion": {"type": "string"},
                "citations": {"type": "array", "items": _CITATION},
            },
            "required": ["outcome", "conclusion", "citations"],
            "additionalProperties": False,
        },
    },
]


def make_tools(case_id: str, run_id: str, allowed_ids: set[str]) -> tuple[list[dict[str, Any]], dict[str, Callable[..., Any]]]:
    """Bind the tools to (case_id, run snapshot). The model can only choose query/source/locator."""

    def search_records(query: str, source: str) -> dict[str, Any]:
        if source not in fts.SOURCES:
            return {"text": f"Unknown source '{source}'.", "hits": []}
        hits = fts.search(case_id, query, source=source, limit=6, allowed_ids=allowed_ids, run_id=run_id)
        if not hits:
            return {"text": "No records matched.", "hits": []}
        return {"text": "\n".join(wrap_untrusted(h.evidence_id, h.locator, h.text) for h in hits),
                "hits": [{"evidence_id": h.evidence_id, "locator": h.locator} for h in hits]}

    def read_record(evidence_id: str, locator: str) -> dict[str, Any]:
        hit = fts.read_record(case_id, evidence_id, locator, allowed_ids=allowed_ids, run_id=run_id, log=True)
        if hit is None:
            return {"text": "Record not found.", "hits": []}
        return {"text": wrap_untrusted(hit.evidence_id, hit.locator, hit.text),
                "hits": [{"evidence_id": hit.evidence_id, "locator": hit.locator}]}

    return TOOL_SCHEMAS, {"search_records": search_records, "read_record": read_record}
