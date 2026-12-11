"""Shared fixtures: a throwaway DATA_DIR per test, seeded users + reference data, FakeLLM,
background threads off (tests drive the worker and outbox directly)."""

from __future__ import annotations

import importlib.util
import os
import sys
from pathlib import Path

import pytest

os.environ.setdefault("SESSION_SECRET", "test-secret")
os.environ["RUN_BACKGROUND_WORKERS"] = "false"
os.environ["LLM_PROVIDER"] = "offline"
os.environ["TICKET_SINK_TOKEN"] = "sink-test-token"
os.environ["TICKET_SINK_URL"] = "http://ticket-sink:8001/tickets"
for _u in ("REVIEWER", "ANALYST", "REVIEWER2"):
    os.environ[f"DEMO_{_u}_PASSWORD"] = f"{_u.lower()}-pw"

from fastapi.testclient import TestClient  # noqa: E402

from app import db  # noqa: E402
from app.agent.graph import runtime  # noqa: E402
from app.config import get_settings, reset_settings  # noqa: E402
from app.guardrails import ratelimit  # noqa: E402
from app.llm.fake import FakeLLM  # noqa: E402

FIXTURES = Path(get_settings().fixtures_dir)
PASSWORDS = {"reviewer": "reviewer-pw", "analyst": "analyst-pw", "reviewer2": "reviewer2-pw"}


@pytest.fixture(autouse=True)
def data_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    reset_settings()
    db.close_thread_connection()
    ratelimit.reset()
    runtime.configure(llm=FakeLLM(), checkpoint_path=str(tmp_path / "checkpoints.db"))
    from app import seed_demo

    seed_demo.seed()
    yield tmp_path
    runtime.configure()
    db.close_thread_connection()
    reset_settings()


@pytest.fixture
def client(data_dir) -> TestClient:
    from app.main import app

    with TestClient(app) as c:
        yield c


def login(client: TestClient, username: str = "reviewer") -> TestClient:
    r = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORDS[username]})
    assert r.status_code == 200, r.text
    return client


@pytest.fixture
def reviewer(client):
    return login(client, "reviewer")


def make_case(client: TestClient, folder: str, title: str = "test case") -> str:
    case_id = client.post("/api/v1/cases", json={"title": title}).json()["case_id"]
    src = FIXTURES / folder
    for name in ("email.eml", "invoice.pdf", "transactions.csv"):
        path = src / name
        if path.exists():
            r = client.post(f"/api/v1/cases/{case_id}/evidence", files={"file": (name, path.read_bytes())})
            assert r.status_code == 201, r.text
    return case_id


def run_case(client: TestClient, case_id: str) -> dict:
    """Queue a run over HTTP, execute it synchronously with the worker code, return RunDetail."""
    from app.worker import claim_next, execute_run

    r = client.post(f"/api/v1/cases/{case_id}/runs")
    assert r.status_code == 202, r.text
    run_id = claim_next()
    assert run_id == r.json()["run_id"]
    execute_run(run_id)
    return client.get(f"/api/v1/cases/{case_id}/runs/{run_id}").json()


def load_ticket_sink():
    for root in (Path(__file__).resolve().parents[1], Path(__file__).resolve().parents[2]):
        path = root / "ticket_sink" / "app.py"
        if path.exists():
            spec = importlib.util.spec_from_file_location("ticket_sink_app", path)
            module = importlib.util.module_from_spec(spec)
            sys.modules["ticket_sink_app"] = module
            spec.loader.exec_module(module)
            return module
    raise FileNotFoundError("ticket_sink/app.py")
