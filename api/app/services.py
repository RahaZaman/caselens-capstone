"""Case / evidence / run operations shared by the HTTP routes and the eval harness."""

from __future__ import annotations

import sqlite3
from typing import Any

from fastapi import HTTPException

from app import audit, db
from app.config import get_settings
from app.guardrails.redact import payload_sha256  # noqa: F401  (re-exported for evals)
from app.guardrails.upload import UploadRejected, safe_filename, validate_upload
from app.ingest.store import parse, store_evidence
from app.models import (
    Budget,
    CaseDetail,
    CaseSummary,
    EvidenceItem,
    RunDetail,
    RunEvent,
    RunSummary,
    Submission,
    TicketDraft,
    Usage,
    User,
)

MAX_EVIDENCE_PER_CASE = 10
CASE_STATUS = {None: "open", "queued": "investigating", "running": "investigating",
               "awaiting_review": "awaiting_review", "completed": "closed", "failed": "open"}


# --------------------------------------------------------------------------- cases

def create_case(title: str, user: User) -> str:
    with db.transaction() as conn:
        if user.role == "reviewer":
            reviewer_id = user.id
        else:
            row = conn.execute("SELECT id FROM users WHERE username = 'reviewer'").fetchone() or \
                conn.execute("SELECT id FROM users WHERE role = 'reviewer' ORDER BY id LIMIT 1").fetchone()
            if row is None:
                raise HTTPException(422, "No reviewer account exists to assign this case to")
            reviewer_id = row["id"]
        case_id = db.next_id(conn, "C")
        conn.execute("INSERT INTO cases(id, title, owner_id, reviewer_id, created_at) VALUES (?, ?, ?, ?, ?)",
                     (case_id, title.strip(), user.id, reviewer_id, db.now_iso()))
    audit.record(user.username, "case_created", case_id, title=title)
    return case_id


def _latest_run(case_id: str) -> sqlite3.Row | None:
    return db.query_one("SELECT id, status FROM runs WHERE case_id = ? ORDER BY created_at DESC, rowid DESC LIMIT 1", (case_id,))


def list_cases(user: User) -> list[CaseSummary]:
    rows = db.query(
        "SELECT c.*, (SELECT COUNT(*) FROM evidence e WHERE e.case_id = c.id) AS n FROM cases c "
        "WHERE c.owner_id = ? OR c.reviewer_id = ? ORDER BY c.created_at DESC", (user.id, user.id))
    out = []
    for r in rows:
        latest = _latest_run(r["id"])
        status = latest["status"] if latest else None
        out.append(CaseSummary(case_id=r["id"], title=r["title"], status=CASE_STATUS[status], created_at=r["created_at"],
                               evidence_count=r["n"], latest_run_status=status))
    return out


def _evidence_item(r: sqlite3.Row) -> EvidenceItem:
    return EvidenceItem(evidence_id=r["id"], kind=r["kind"], filename=r["filename"], sha256=r["sha256"], size=r["size"],
                        created_at=r["created_at"])


def case_detail(case: sqlite3.Row) -> CaseDetail:
    users = {r["id"]: r["username"] for r in db.query("SELECT id, username FROM users")}
    evidence = db.query("SELECT * FROM evidence WHERE case_id = ? ORDER BY rowid_pk", (case["id"],))
    refs = db.query("SELECT * FROM evidence WHERE case_id IS NULL ORDER BY id DESC")
    runs = db.query("SELECT id, status, created_at, result_json FROM runs WHERE case_id = ? ORDER BY created_at DESC, rowid DESC",
                    (case["id"],))
    latest = runs[0]["status"] if runs else None
    return CaseDetail(
        case_id=case["id"], title=case["title"], status=CASE_STATUS[latest], owner=users.get(case["owner_id"], "?"),
        reviewer=users.get(case["reviewer_id"], "?"), created_at=case["created_at"],
        evidence=[_evidence_item(r) for r in evidence], reference_sources=[_evidence_item(r) for r in refs],
        runs=[RunSummary(run_id=r["id"], status=r["status"], created_at=r["created_at"],
                         risk=(db.loads(r["result_json"], {}).get("report") or {}).get("risk")) for r in runs],
    )


# --------------------------------------------------------------------------- evidence

def upload(case_id: str, filename: str, raw: bytes, actor: str) -> dict[str, Any]:
    """G1 validation → parse (422 on bad structure) → store original + parsed + FTS chunks."""
    count = db.query_one("SELECT COUNT(*) AS n FROM evidence WHERE case_id = ?", (case_id,))["n"]
    if count >= MAX_EVIDENCE_PER_CASE:
        raise UploadRejected(422, f"A case holds at most {MAX_EVIDENCE_PER_CASE} files")
    kind = validate_upload(filename, raw)
    parsed = parse(kind, raw)
    name = safe_filename(filename)
    evidence_id = store_evidence(case_id, name, raw, parsed)
    row = db.query_one("SELECT * FROM evidence WHERE case_id = ? AND id = ?", (case_id, evidence_id))
    audit.record(actor, "evidence_uploaded", case_id, evidence_id=evidence_id, kind=kind, sha256=row["sha256"], flags=parsed.flags)
    return {"evidence_id": evidence_id, "kind": kind, "filename": name, "sha256": row["sha256"], "size": row["size"]}


# --------------------------------------------------------------------------- runs

def create_run(case_id: str, user: User, mode: str = "agent") -> str:
    evidence = db.query("SELECT id, kind, sha256 FROM evidence WHERE case_id = ? ORDER BY rowid_pk", (case_id,))
    if not any(e["kind"] in ("eml", "pdf") for e in evidence):
        raise HTTPException(422, "Upload at least an email or an invoice before starting a run")
    with db.transaction() as conn:
        busy = conn.execute("SELECT id FROM runs WHERE case_id = ? AND status IN ('queued', 'running')", (case_id,)).fetchone()
        if busy:
            raise HTTPException(409, f"Run {busy['id']} is already in progress for this case")
        run_id = db.next_id(conn, "R")
        snapshot = [{"evidence_id": e["id"], "sha256": e["sha256"]} for e in evidence]
        conn.execute("INSERT INTO runs(id, case_id, status, mode, snapshot_json, created_by, created_at) VALUES (?, ?, 'queued', ?, ?, ?, ?)",
                     (run_id, case_id, mode, db.dumps(snapshot), user.id, db.now_iso()))
    audit.record(user.username, "run_created", case_id, run_id=run_id, snapshot=snapshot)
    return run_id


def _draft(row: sqlite3.Row) -> TicketDraft:
    ob = db.query_one("SELECT status, attempts, receipt_json, updated_at FROM outbox WHERE run_id = ? AND draft_version = ?",
                      (row["run_id"], row["version"]))
    if ob is None:
        submission = Submission(status="none")
    else:
        receipt = db.loads(ob["receipt_json"], {}) or {}
        submission = Submission(status=ob["status"], receipt_id=receipt.get("receipt_id"),
                                delivered_at=receipt.get("received_at") if ob["status"] == "delivered" else None, attempts=ob["attempts"])
    return TicketDraft(run_id=row["run_id"], version=row["version"], status=row["status"], created_by=row["created_by"],
                       created_at=row["created_at"], payload=db.loads(row["payload_json"]), payload_sha256=row["payload_sha256"],
                       destination=get_settings().ticket_destination_label, submission=submission)


def run_detail(case_id: str, run_id: str) -> RunDetail:
    row = db.query_one("SELECT * FROM runs WHERE id = ? AND case_id = ?", (run_id, case_id))
    if row is None:
        raise HTTPException(404, "Run not found")
    result = db.loads(row["result_json"], {})
    events = [RunEvent(seq=e["seq"], ts=e["ts"], node=e["node"], type=e["type"], summary=e["summary"], payload=db.loads(e["payload_json"], {}))
              for e in db.query("SELECT * FROM run_events WHERE run_id = ? ORDER BY seq", (run_id,))]
    drafts = [_draft(d) for d in db.query("SELECT * FROM ticket_drafts WHERE run_id = ? ORDER BY version", (run_id,))]
    s = get_settings()
    started = result.get("started_at")
    import time as _t
    from datetime import datetime

    if started and row["finished_at"]:
        elapsed = datetime.fromisoformat(row["finished_at"]).timestamp() - started
    elif started:
        elapsed = _t.time() - started
    else:
        elapsed = 0.0
    plan = [{"check_id": p.get("check_id", f"K{i}"), "kind": p["kind"], "rationale": p["rationale"], "status": p["status"],
             "added_by_revision": p.get("added_by_revision")} for i, p in enumerate(result.get("plan", []), 1)]
    checks = [{"check_id": c.get("check_id", ""), "kind": c["kind"], "outcome": c["outcome"], "detail": c["detail"],
               "citations": c["citations"]} for c in result.get("check_results", [])]
    return RunDetail(
        run_id=run_id, case_id=case_id, status=row["status"], created_at=row["created_at"], started_at=row["started_at"],
        finished_at=row["finished_at"], plan=plan, checks_completed=checks,
        unresolved_questions=result.get("unresolved_questions", []), events=events, report=result.get("report"),
        ticket=drafts[-1] if drafts else None, ticket_versions=drafts,
        usage=Usage(llm_calls=row["llm_calls"], input_tokens=row["input_tokens"], output_tokens=row["output_tokens"],
                    cost_usd=round(row["cost_usd"], 6)),
        budget=Budget(iterations_used=result.get("iterations", 0), max_iterations=s.max_iterations,
                      elapsed_s=round(max(elapsed, 0.0), 1), timeout_s=s.run_timeout_s),
        error=row["error"],
    )


def run_export(case_id: str, run_id: str) -> dict[str, Any]:
    detail = run_detail(case_id, run_id).model_dump(mode="json")
    result = db.loads(db.query_one("SELECT result_json FROM runs WHERE id = ?", (run_id,))["result_json"], {})
    access = [{"tool": r["tool"], "bound_case_id": r["case_id"], "query": r["query"], "returned": db.loads(r["returned"], []), "ts": r["ts"]}
              for r in db.query("SELECT * FROM tool_access_log WHERE run_id = ? ORDER BY id", (run_id,))]
    return {
        "exported_at": db.now_iso(),
        "case_id": case_id,
        "run": detail,
        "plan_revisions": result.get("plan_revisions", []),
        "retrieval_log": result.get("retrieval_log", []),
        "citation_stats": result.get("citation_stats"),
        "tool_access_log": access,
    }
