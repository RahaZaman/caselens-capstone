"""Approval policy gate (guardrail G7) — the API half of advanced feature #3.

All validation happens before any side effect, in this order:
1. 404  user cannot access the case (owner or assigned reviewer only)
2. 403  user is not the case's assigned reviewer
3. Idempotency-Key: same key + same request hash → replay the stored response;
   same key + different request → 409
4. 409  run not awaiting review, or draft_version is not the latest pending version
5. 422  edits missing for "edit", or present for approve/reject; edited payload fails the schema
Then ONE transaction: insert review; edit → supersede vN and store redacted vN+1;
approve → mark vN approved + insert outbox row (bound to the payload sha256); reject → mark
rejected (no outbox row). After commit, the graph is resumed with Command(resume=...).
"""

from __future__ import annotations

import hashlib
import logging

from fastapi import HTTPException
from pydantic import ValidationError

from app import audit, db
from app.agent import trace
from app.auth import require_case_access, require_reviewer
from app.guardrails.redact import payload_sha256, redact_ticket
from app.models import ReviewRequest, ReviewResponse, User

log = logging.getLogger("caselens.gate")


def _request_hash(case_id: str, body: ReviewRequest) -> str:
    return hashlib.sha256(f"{case_id}|{body.model_dump_json()}".encode()).hexdigest()


def handle_review(case_id: str, body: ReviewRequest, idempotency_key: str, user: User) -> ReviewResponse:
    case = require_case_access(case_id, user)  # 404
    require_reviewer(case, user)  # 403

    req_hash = _request_hash(case_id, body)
    prior = db.query_one("SELECT request_hash, response_json FROM reviews WHERE idempotency_key = ?", (idempotency_key,))
    if prior is not None:
        if prior["request_hash"] != req_hash:
            raise HTTPException(409, "Idempotency-Key was already used for a different request")
        return ReviewResponse.model_validate(db.loads(prior["response_json"]))

    run = db.query_one("SELECT id, status FROM runs WHERE id = ? AND case_id = ?", (body.run_id, case_id))
    if run is None:
        raise HTTPException(404, "Run not found")
    if run["status"] != "awaiting_review":
        raise HTTPException(409, f"Run is not awaiting review (status: {run['status']})")
    latest = db.query_one("SELECT * FROM ticket_drafts WHERE run_id = ? ORDER BY version DESC LIMIT 1", (body.run_id,))
    if latest is None or latest["version"] != body.draft_version or latest["status"] != "pending":
        raise HTTPException(409, f"Draft v{body.draft_version} is stale; the latest version is v{latest['version'] if latest else '?'}")

    new_payload = None
    if body.decision == "edit":
        if body.edits is None or not body.edits.model_dump(exclude_none=True):
            raise HTTPException(422, "An edit decision needs at least one edited field")
        merged = {**db.loads(latest["payload_json"]), **body.edits.model_dump(exclude_none=True)}
        try:
            new_payload = redact_ticket(merged)  # reviewer edits are redacted too (G6)
        except ValidationError as exc:
            raise HTTPException(422, f"Edited ticket is invalid: {exc.errors()[0]['msg']}") from exc
    elif body.edits is not None:
        raise HTTPException(422, f"edits are only allowed with decision 'edit', not '{body.decision}'")

    run_id, version = body.run_id, body.draft_version
    with db.transaction() as conn:
        # re-check inside the write lock (two tabs approving at once)
        current = conn.execute("SELECT status FROM ticket_drafts WHERE run_id = ? AND version = ?", (run_id, version)).fetchone()
        if current is None or current["status"] != "pending":
            raise HTTPException(409, "Draft changed while the request was being processed")
        review_id = db.next_id(conn, "REV")
        new_version = version + 1 if body.decision == "edit" else None
        submission = "queued" if body.decision == "approve" else "none"
        response = ReviewResponse(review_id=review_id, decision=body.decision, draft_version=version,
                                  new_version=new_version, submission_status=submission)
        conn.execute(
            "INSERT INTO reviews(id, case_id, run_id, draft_version, decision, reviewer_id, idempotency_key, request_hash, response_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (review_id, case_id, run_id, version, body.decision, user.id, idempotency_key, req_hash, response.model_dump_json(), db.now_iso()),
        )
        if body.decision == "edit":
            conn.execute("UPDATE ticket_drafts SET status = 'superseded' WHERE run_id = ? AND version = ?", (run_id, version))
            conn.execute(
                "INSERT INTO ticket_drafts(run_id, version, status, created_by, created_at, payload_json, payload_sha256) "
                "VALUES (?, ?, 'pending', ?, ?, ?, ?)",
                (run_id, new_version, user.username, db.now_iso(), db.dumps(new_payload), payload_sha256(new_payload)),
            )
        elif body.decision == "approve":
            conn.execute("UPDATE ticket_drafts SET status = 'approved' WHERE run_id = ? AND version = ?", (run_id, version))
            conn.execute(
                "INSERT INTO outbox(review_id, run_id, draft_version, payload_json, payload_sha256, idempotency_key, status, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, 'queued', ?)",
                (review_id, run_id, version, latest["payload_json"], latest["payload_sha256"], f"ticket-{run_id}-v{version}", db.now_iso()),
            )
        else:
            conn.execute("UPDATE ticket_drafts SET status = 'rejected' WHERE run_id = ? AND version = ?", (run_id, version))
    audit.record(user.username, f"review_{body.decision}", case_id, run_id=run_id, draft_version=version, review_id=review_id)
    trace.emit(run_id, "human_review", "review",
               f"{user.username} chose {body.decision} on v{version}" + (f" → v{new_version}" if new_version else "")
               + (" (ticket queued for delivery)" if submission == "queued" else ""),
               {"decision": body.decision, "draft_version": version, "new_version": new_version, "comment": body.comment})

    from app.worker import resume_with

    try:
        resume_with(run_id, {"decision": body.decision, "draft_version": version, "new_version": new_version,
                             "review_id": review_id, "reviewer": user.username})
    except Exception:  # noqa: BLE001 — decision is committed; the worker re-delivers it on restart
        log.exception("resume after review %s failed", review_id)
    return response
