"""Open access (no login page): guests get isolated workspaces and the guardrails still apply."""

import pytest
from conftest import make_case, run_case
from fastapi.testclient import TestClient

from app import db
from app.config import reset_settings


@pytest.fixture
def open_access(monkeypatch):
    monkeypatch.setenv("OPEN_ACCESS", "true")
    reset_settings()


def _guest(client: TestClient) -> dict:
    r = client.post("/api/v1/auth/guest")
    assert r.status_code == 200, r.text
    return r.json()


def test_guest_endpoint_is_off_by_default(client, monkeypatch):
    monkeypatch.setenv("OPEN_ACCESS", "false")
    reset_settings()
    assert client.post("/api/v1/auth/guest").status_code == 404
    assert client.get("/api/v1/cases").status_code == 401


def test_guest_can_run_and_approve_own_case(open_access, client):
    user = _guest(client)
    assert user["is_guest"] and user["role"] == "reviewer"
    assert _guest(client)["id"] == user["id"]  # same browser keeps its workspace
    case_id = make_case(client, "demo/2-mismatch-no-approval")
    run = run_case(client, case_id)
    assert run["status"] == "awaiting_review"
    r = client.post(f"/api/v1/cases/{case_id}/reviews", headers={"Idempotency-Key": "guest-approve-1"},
                    json={"run_id": run["run_id"], "draft_version": 1, "decision": "approve"})
    assert r.status_code == 202, r.text


def test_guests_cannot_see_each_other(open_access, client):
    from app.main import app

    _guest(client)
    case_id = make_case(client, "demo/1-normal")
    other = TestClient(app)  # a second browser: no shared cookies
    _guest(other)
    assert other.get("/api/v1/cases").json() == []
    assert other.get(f"/api/v1/cases/{case_id}").status_code == 404
    assert other.post(f"/api/v1/cases/{case_id}/runs").status_code == 404


def test_guest_accounts_have_no_password_login(open_access, client):
    name = _guest(client)["username"]
    for pw in ("!", "guest"):
        assert client.post("/api/v1/auth/login", json={"username": name, "password": pw}).status_code == 401


def test_daily_run_cap_is_site_wide(open_access, client, monkeypatch):
    from app.main import app

    monkeypatch.setenv("RUNS_PER_DAY", "1")
    reset_settings()
    _guest(client)
    run_case(client, make_case(client, "demo/1-normal"))
    other = TestClient(app)
    _guest(other)
    case_id = make_case(other, "demo/1-normal")
    assert other.post(f"/api/v1/cases/{case_id}/runs").status_code == 429  # a new guest does not reset the cap
    assert db.query_one("SELECT COUNT(*) AS n FROM runs WHERE case_id = ?", (case_id,))["n"] == 0
