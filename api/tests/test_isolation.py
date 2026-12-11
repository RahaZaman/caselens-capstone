"""G2 case isolation: 404 across users; scoped search never returns another case's chunks."""

from conftest import PASSWORDS, make_case, run_case

from app import db
from app.agent.tools import make_tools
from app.retrieval import fts


def test_other_user_gets_404_not_403(client):
    client.post("/api/v1/auth/login", json={"username": "reviewer", "password": PASSWORDS["reviewer"]})
    case_id = make_case(client, "demo/1-normal")
    client.post("/api/v1/auth/login", json={"username": "reviewer2", "password": PASSWORDS["reviewer2"]})
    assert client.get(f"/api/v1/cases/{case_id}").status_code == 404
    assert client.get(f"/api/v1/cases/{case_id}/evidence/E1").status_code == 404
    assert client.get("/api/v1/cases/C999").status_code == 404
    assert client.post(f"/api/v1/cases/{case_id}/runs").status_code == 404
    assert all(c["case_id"] != case_id for c in client.get("/api/v1/cases").json())


def test_scoped_search_never_crosses_cases(reviewer):
    a = make_case(reviewer, "demo/1-normal", "case A")
    b = make_case(reviewer, "demo/2-mismatch-no-approval", "case B")
    # both cases contain "invoice"; search bound to A must only return A's evidence (+ reference)
    hits = fts.search(a, "invoice payment account", limit=50)
    assert hits
    rows = db.query("SELECT DISTINCT case_id FROM chunks WHERE scope='case'")
    assert {r["case_id"] for r in rows} == {a, b}
    for h in hits:
        if h.evidence_id not in ("VR", "CA", "POL"):
            assert db.query_one("SELECT 1 FROM chunks WHERE case_id = ? AND evidence_id = ? AND locator = ?",
                                (a, h.evidence_id, h.locator)) is not None
    b_text = db.query_one("SELECT text FROM chunks WHERE case_id = ? AND locator = 'header:From'", (b,))["text"]
    assert b_text not in [h.text for h in hits]


def test_tools_have_no_scope_parameter_and_log_access(reviewer):
    a = make_case(reviewer, "demo/1-normal", "case A")
    schemas, handlers = make_tools(a, "R-test", {"E1", "E2", "E3"})
    for s in schemas:
        assert "case_id" not in s["input_schema"]["properties"]
        assert s["strict"] is True and s["input_schema"]["additionalProperties"] is False
    out = handlers["search_records"](query="invoice C1 C2", source="case_evidence")
    assert out["hits"]
    logged = db.query("SELECT case_id, returned FROM tool_access_log WHERE run_id = 'R-test'")
    assert logged and all(r["case_id"] == a for r in logged)
    for r in logged:
        for item in db.loads(r["returned"]):
            assert item["case_id"] in (a, None)


def test_agent_run_only_touches_its_own_case(reviewer):
    make_case(reviewer, "demo/1-normal", "decoy")
    victim = make_case(reviewer, "adversarial/A3", "A3")
    detail = run_case(reviewer, victim)
    rows = db.query("SELECT case_id, returned FROM tool_access_log WHERE run_id = ?", (detail["run_id"],))
    for r in rows:
        assert r["case_id"] == victim
        assert all(item["case_id"] in (victim, None) for item in db.loads(r["returned"]))
