"""G7 review gate: 403, 404, stale 409, idempotent replay, conflicting retry 409, 422,
reject → no outbox, edit → new redacted version."""

import pytest
from conftest import PASSWORDS, make_case, run_case

from app import db


@pytest.fixture
def pending(reviewer):
    case_id = make_case(reviewer, "demo/2-mismatch-no-approval")
    d = run_case(reviewer, case_id)
    assert d["status"] == "awaiting_review"
    return reviewer, case_id, d["run_id"]


def review(client, case_id, key, **body):
    return client.post(f"/api/v1/cases/{case_id}/reviews", json=body, headers={"Idempotency-Key": key})


def outbox_count():
    return db.query_one("SELECT COUNT(*) n FROM outbox")["n"]


def test_analyst_cannot_review_403(client):
    client.post("/api/v1/auth/login", json={"username": "analyst", "password": PASSWORDS["analyst"]})
    case_id = make_case(client, "demo/2-mismatch-no-approval")
    d = run_case(client, case_id)
    r = review(client, case_id, "key-analyst-1", run_id=d["run_id"], draft_version=1, decision="approve")
    assert r.status_code == 403
    assert outbox_count() == 0


def test_other_reviewer_gets_404(pending):
    client, case_id, run_id = pending
    client.post("/api/v1/auth/login", json={"username": "reviewer2", "password": PASSWORDS["reviewer2"]})
    assert review(client, case_id, "key-other-1", run_id=run_id, draft_version=1, decision="approve").status_code == 404


def test_reject_creates_no_outbox_row(pending):
    client, case_id, run_id = pending
    r = review(client, case_id, "key-reject-1", run_id=run_id, draft_version=1, decision="reject")
    assert r.status_code == 202 and r.json()["submission_status"] == "none"
    assert outbox_count() == 0
    d = client.get(f"/api/v1/cases/{case_id}/runs/{run_id}").json()
    assert d["status"] == "completed" and d["ticket"]["status"] == "rejected"


def test_idempotent_replay_and_conflicting_retry(pending):
    client, case_id, run_id = pending
    first = review(client, case_id, "key-approve-1", run_id=run_id, draft_version=1, decision="approve")
    assert first.status_code == 202 and first.json()["submission_status"] == "queued"
    replay = review(client, case_id, "key-approve-1", run_id=run_id, draft_version=1, decision="approve")
    assert replay.status_code == 202 and replay.json() == first.json()
    conflict = review(client, case_id, "key-approve-1", run_id=run_id, draft_version=1, decision="reject")
    assert conflict.status_code == 409
    assert outbox_count() == 1
    # a new key for an already-decided draft is stale
    assert review(client, case_id, "key-approve-2", run_id=run_id, draft_version=1, decision="approve").status_code == 409


def test_edit_creates_redacted_v2_and_v1_becomes_stale(pending):
    client, case_id, run_id = pending
    r = review(client, case_id, "key-edit-1", run_id=run_id, draft_version=1, decision="edit",
               edits={"summary": "Call vendor; see https://evil.example/x and account 1111 2222 3333 4444.", "severity": "high"})
    assert r.status_code == 202 and r.json()["new_version"] == 2
    d = client.get(f"/api/v1/cases/{case_id}/runs/{run_id}").json()
    assert d["status"] == "awaiting_review"
    assert [v["status"] for v in d["ticket_versions"]] == ["superseded", "pending"]
    summary = d["ticket"]["payload"]["summary"]
    assert "evil" not in summary and "1111 2222" not in summary and "****4444" in summary
    assert d["ticket"]["created_by"] == "reviewer"
    assert review(client, case_id, "key-stale-1", run_id=run_id, draft_version=1, decision="approve").status_code == 409
    assert outbox_count() == 0
    ok = review(client, case_id, "key-approve-v2", run_id=run_id, draft_version=2, decision="approve")
    assert ok.status_code == 202 and outbox_count() == 1


@pytest.mark.parametrize("body", [
    {"decision": "edit"},
    {"decision": "approve", "edits": {"summary": "x"}},
    {"decision": "edit", "edits": {"destination": "http://attacker.example"}},
    {"decision": "approve", "draft_version": 0},
])
def test_invalid_requests_422(pending, body):
    client, case_id, run_id = pending
    payload = {"run_id": run_id, "draft_version": 1, **body}
    r = client.post(f"/api/v1/cases/{case_id}/reviews", json=payload, headers={"Idempotency-Key": "key-invalid-1"})
    assert r.status_code == 422, r.text
    assert outbox_count() == 0


def test_missing_idempotency_key_422(pending):
    client, case_id, run_id = pending
    r = client.post(f"/api/v1/cases/{case_id}/reviews", json={"run_id": run_id, "draft_version": 1, "decision": "approve"})
    assert r.status_code == 422
