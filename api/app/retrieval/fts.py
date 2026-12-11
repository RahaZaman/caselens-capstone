"""Scoped full-text search (guardrail G2).

Why lexical FTS5 and not embeddings: the decisive tokens here are exact identifiers
(account last4, invoice ids, vendor ids, domains), which BM25 matches precisely, with no
embedding API cost or extra service.

Every query is constrained in SQL:
    (scope='case' AND case_id = :bound_case_id AND evidence_id IN :run_snapshot) OR scope='reference'
The caller cannot widen it — the case id and snapshot come from the run, not from the model.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from app import db

Source = Literal["case_evidence", "vendor_registry", "change_approvals", "policies", "transactions"]
SOURCES: tuple[str, ...] = ("case_evidence", "vendor_registry", "change_approvals", "policies", "transactions")


@dataclass
class Hit:
    evidence_id: str
    locator: str
    source: str
    text: str
    score: float


def _match_expression(query: str) -> str | None:
    # single letters (e.g. the "v" in "V-1003") match nearly every row and drown the ranking
    tokens = [t for t in re.findall(r"[A-Za-z0-9]+", query.lower()) if len(t) > 1][:16]
    if not tokens:
        return None
    return " OR ".join(f'"{t}"' for t in dict.fromkeys(tokens))


def _scope_sql(allowed_ids: set[str] | None) -> tuple[str, list[str]]:
    if allowed_ids is None:
        return "((c.scope = 'case' AND c.case_id = ?) OR c.scope = 'reference')", []
    ids = sorted(i for i in allowed_ids if i not in ("VR", "CA", "POL")) or ["__none__"]
    marks = ",".join("?" for _ in ids)
    return f"((c.scope = 'case' AND c.case_id = ? AND c.evidence_id IN ({marks})) OR c.scope = 'reference')", ids


def _log(run_id: str | None, case_id: str, tool: str, query: str, hits: list[Hit]) -> None:
    returned = [{"case_id": case_id if h.evidence_id not in ("VR", "CA", "POL") else None,
                 "evidence_id": h.evidence_id, "locator": h.locator} for h in hits]
    db.execute(
        "INSERT INTO tool_access_log(run_id, case_id, tool, query, returned, ts) VALUES (?, ?, ?, ?, ?, ?)",
        (run_id, case_id, tool, query, db.dumps(returned), db.now_iso()),
    )


def search(case_id: str, query: str, source: str | None = None, limit: int = 8,
           allowed_ids: set[str] | None = None, run_id: str | None = None) -> list[Hit]:
    """Run a BM25 query under the case scope and log what was returned to tool_access_log."""
    match = _match_expression(query)
    hits: list[Hit] = []
    if match:
        scope, ids = _scope_sql(allowed_ids)
        params: list[object] = [match, case_id, *ids]
        source_sql = ""
        if source:
            source_sql = " AND c.source = ?"
            params.append(source)
        params.append(limit)
        rows = db.query(
            "SELECT c.evidence_id, c.locator, c.source, c.text, bm25(chunks_fts) AS score "
            "FROM chunks_fts JOIN chunks c ON c.id = chunks_fts.rowid "
            f"WHERE chunks_fts MATCH ? AND {scope}{source_sql} ORDER BY score LIMIT ?",
            params,
        )
        hits = [Hit(r["evidence_id"], r["locator"], r["source"], r["text"], float(r["score"])) for r in rows]
    _log(run_id, case_id, "search_records", f"[{source or 'any'}] {query}", hits)
    return hits


def read_record(case_id: str, evidence_id: str, locator: str, allowed_ids: set[str] | None = None,
                run_id: str | None = None, log: bool = False) -> Hit | None:
    """Fetch one chunk by citation, under the same scope rule."""
    scope, ids = _scope_sql(allowed_ids)
    row = db.query_one(
        f"SELECT c.evidence_id, c.locator, c.source, c.text FROM chunks c WHERE {scope} AND c.evidence_id = ? AND c.locator = ?",
        [case_id, *ids, evidence_id, locator],
    )
    hit = Hit(row["evidence_id"], row["locator"], row["source"], row["text"], 0.0) if row else None
    if log:
        _log(run_id, case_id, "read_record", f"{evidence_id} {locator}", [hit] if hit else [])
    return hit
