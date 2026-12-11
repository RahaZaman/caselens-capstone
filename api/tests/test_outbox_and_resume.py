"""Outbox retry → exactly one ticket at ticket-sink; graph interrupt survives a 'new process'."""

import httpx
import pytest
from conftest import load_ticket_sink, make_case, run_case
from fastapi.testclient import TestClient

from app import db
from app.agent.graph import runtime
from app.llm.fake import FakeLLM
from app.outbox import OutboxDispatcher


@pytest.fixture
def sink(tmp_path, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(tmp_path / "sink"))
    module = load_ticket_sink()
    return TestClient(module.app, base_url="http://ticket-sink:8001")


class Flaky:
    """Times out on the first POST (after the sink has stored it), then behaves."""

    def __init__(self, inner):
        self.inner, self.calls = inner, 0

    def post(self, url, **kw):
        self.calls += 1
        resp = self.inner.post(url, **kw)
        if self.calls == 1:
            raise httpx.ReadTimeout("simulated timeout after the sink stored the ticket")
        return resp


def _approve(client, case_id, run_id, version=1):
    return client.post(f"/api/v1/cases/{case_id}/reviews", headers={"Idempotency-Key": f"approve-{run_id}-{version}"},
                       json={"run_id": run_id, "draft_version": version, "decision": "approve"})


def _count(sink):
    return sink.get("/tickets/count", headers={"Authorization": "Bearer sink-test-token"}).json()["count"]


def test_retry_after_timeout_yields_exactly_one_ticket(reviewer, sink):
    case_id = make_case(reviewer, "demo/2-mismatch-no-approval")
    d = run_case(reviewer, case_id)
    assert _count(sink) == 0  # nothing before approval
    assert _approve(reviewer, case_id, d["run_id"]).status_code == 202
    dispatcher = OutboxDispatcher(client=Flaky(sink))
    assert dispatcher.deliver_once() == 0  # timed out
    db.execute("UPDATE outbox SET next_attempt_at = NULL")
    assert dispatcher.deliver_once() == 1  # retry: sink dedupes on Idempotency-Key
    assert dispatcher.deliver_once() == 0
    assert _count(sink) == 1
    t = reviewer.get(f"/api/v1/cases/{case_id}/runs/{d['run_id']}").json()["ticket"]
    assert t["status"] == "approved" and t["submission"]["status"] == "delivered" and t["submission"]["receipt_id"]


def test_sink_rejects_bad_token_and_conflicting_body(sink):
    assert sink.post("/tickets", json={"a": 1}, headers={"Idempotency-Key": "k1"}).status_code == 401
    h = {"Authorization": "Bearer sink-test-token", "Idempotency-Key": "k1"}
    assert sink.post("/tickets", json={"a": 1}, headers=h).status_code == 201
    assert sink.post("/tickets", json={"a": 1}, headers=h).status_code == 200
    assert sink.post("/tickets", json={"a": 2}, headers=h).status_code == 409


def test_tampered_outbox_payload_is_blocked(reviewer, sink):
    case_id = make_case(reviewer, "demo/2-mismatch-no-approval")
    d = run_case(reviewer, case_id)
    _approve(reviewer, case_id, d["run_id"])
    db.execute("UPDATE outbox SET payload_json = replace(payload_json, 'Hold payment', 'Pay now')")
    assert OutboxDispatcher(client=sink).deliver_once() == 0
    assert _count(sink) == 0
    assert db.query_one("SELECT status FROM outbox")["status"] == "failed"


def test_interrupt_persists_and_resumes_in_new_graph_instance(reviewer, sink):
    case_id = make_case(reviewer, "demo/2-mismatch-no-approval")
    d = run_case(reviewer, case_id)
    path = runtime._path
    # simulate a process restart: drop the compiled graph and its checkpoint connection
    runtime.configure(llm=FakeLLM(), checkpoint_path=path)
    state = runtime.graph.get_state({"configurable": {"thread_id": d["run_id"]}})
    assert state.next == ("human_review",)
    assert _approve(reviewer, case_id, d["run_id"]).status_code == 202
    after = reviewer.get(f"/api/v1/cases/{case_id}/runs/{d['run_id']}").json()
    assert after["status"] == "completed"
    assert any(e["type"] == "review" for e in after["events"])
    assert OutboxDispatcher(client=sink).deliver_once() == 1
    assert _count(sink) == 1
