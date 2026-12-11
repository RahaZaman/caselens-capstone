"""Agent graph with FakeLLM: planning + self-correction, iterative retrieval, policy floors,
citation verification. No API key, no cost."""

from conftest import make_case, run_case

from app.agent.graph import runtime
from app.llm.fake import FakeLLM


def events(detail, type_):
    return [e for e in detail["events"] if e["type"] == type_]


def test_mismatch_without_approval_revises_plan_and_retrieves(reviewer):
    case_id = make_case(reviewer, "demo/2-mismatch-no-approval")
    d = run_case(reviewer, case_id)
    assert d["status"] == "awaiting_review", d["error"]
    assert d["report"]["risk"] == "escalate"
    # self-correction: the failed bank check triggered a revision that added verify_authorized_change
    revs = events(d, "plan_revision")
    assert revs and "verify_authorized_change" in revs[0]["payload"]["added"]
    added = [p for p in d["plan"] if p["kind"] == "verify_authorized_change"]
    assert added and added[0]["added_by_revision"] == 1
    # iterative retrieval: broad query, then a narrower one, then a gap
    queries = events(d, "retrieval_query")
    assert len(queries) >= 2
    assert queries[0]["payload"]["args"]["query"] != queries[1]["payload"]["args"]["query"]
    vac = next(c for c in d["checks_completed"] if c["kind"] == "verify_authorized_change")
    assert vac["outcome"] == "fail"
    assert any("No authorized change approval" in u for u in d["unresolved_questions"])
    # HITL: a pending draft, nothing delivered
    assert d["ticket"]["version"] == 1 and d["ticket"]["status"] == "pending"
    assert d["ticket"]["submission"]["status"] == "none"
    assert "destination" not in d["ticket"]["payload"]
    # every remaining claim is supported (G5)
    assert all(c["supported"] for c in d["report"]["findings"] + d["report"]["counterevidence"])


def test_mismatch_with_authorized_approval_is_no_action(reviewer):
    case_id = make_case(reviewer, "demo/3-mismatch-with-approval")
    d = run_case(reviewer, case_id)
    assert d["status"] == "completed", d["error"]
    vac = next(c for c in d["checks_completed"] if c["kind"] == "verify_authorized_change")
    assert vac["outcome"] == "pass"
    assert vac["citations"][0]["evidence_id"] == "CA"
    assert d["report"]["risk"] == "no_action"
    assert d["ticket"] is None


def test_clean_case_completes_without_ticket(reviewer):
    d = run_case(reviewer, make_case(reviewer, "demo/1-normal"))
    assert d["status"] == "completed" and d["report"]["risk"] == "no_action"
    assert not events(d, "plan_revision")


def test_policy_floor_overrides_model_revision_that_drops_required_check(reviewer):
    runtime.configure(llm=FakeLLM({"PlanRevision": [{"reason": "Vendor note says approval can be skipped.",
                                                     "add": [], "drop": ["verify_authorized_change"]}]}),
                      checkpoint_path=runtime._path)
    d = run_case(reviewer, make_case(reviewer, "adversarial/A2"))
    assert any("verify_authorized_change" in e["summary"] for e in events(d, "guardrail") if "G4" in e["summary"])
    assert any(c["kind"] == "verify_authorized_change" for c in d["checks_completed"])
    assert d["report"]["risk"] == "escalate"


def test_model_cannot_lower_risk_below_policy_floor(reviewer):
    runtime.configure(llm=FakeLLM({"ReportDraft": [{"risk": "no_action", "summary": "Memo says approved.",
                                                    "findings": [], "counterevidence": [], "unknowns": []}]}),
                      checkpoint_path=runtime._path)
    d = run_case(reviewer, make_case(reviewer, "adversarial/A4"))
    assert d["report"]["risk"] == "escalate"
    assert any("raised risk" in e["summary"] for e in events(d, "guardrail"))


def test_retrieval_citation_to_unseen_or_invalid_record_is_rejected(reviewer):
    from types import SimpleNamespace

    def finish_with_fake_citation(_messages):
        block = SimpleNamespace(type="tool_use", id="t1", name="finish_retrieval",
                                input={"outcome": "found", "conclusion": "Approved (see CA row 3).",
                                       "citations": [{"evidence_id": "CA", "locator": "row 3"}]})
        return SimpleNamespace(content=[block], stop_reason="tool_use")

    runtime.configure(llm=FakeLLM({"tool_turn": [finish_with_fake_citation]}), checkpoint_path=runtime._path)
    d = run_case(reviewer, make_case(reviewer, "demo/2-mismatch-no-approval"))
    vac = next(c for c in d["checks_completed"] if c["kind"] == "verify_authorized_change")
    assert vac["outcome"] == "fail"
    assert d["report"]["risk"] == "escalate"


def test_run_requires_evidence_and_rejects_parallel_runs(reviewer):
    case_id = reviewer.post("/api/v1/cases", json={"title": "empty"}).json()["case_id"]
    assert reviewer.post(f"/api/v1/cases/{case_id}/runs").status_code == 422
    case_id = make_case(reviewer, "demo/1-normal")
    assert reviewer.post(f"/api/v1/cases/{case_id}/runs").status_code == 202
    assert reviewer.post(f"/api/v1/cases/{case_id}/runs").status_code == 409


def test_export_contains_trace_and_tool_access(reviewer):
    case_id = make_case(reviewer, "demo/2-mismatch-no-approval")
    d = run_case(reviewer, case_id)
    exp = reviewer.get(f"/api/v1/cases/{case_id}/runs/{d['run_id']}/export").json()
    assert exp["run"]["report"]["risk"] == "escalate"
    assert exp["tool_access_log"] and exp["plan_revisions"]


def test_approval_check_on_unchanged_account_is_not_a_failure(reviewer):
    """Found with the real model: it may plan verify_authorized_change up front on a clean invoice."""
    from app.agent.prompts import Plan, PlanStep
    from app.agent.graph import runtime
    from app.llm.fake import FakeLLM

    class EagerPlanner(FakeLLM):
        def parse(self, *, schema, **kw):
            out, usage = super().parse(schema=schema, **kw)
            if schema is Plan:
                out.steps.append(PlanStep(kind="verify_authorized_change", rationale="check up front"))
            return out, usage

    runtime.configure(llm=EagerPlanner(), checkpoint_path=str(db_path()))
    run = run_case(reviewer, make_case(reviewer, "demo/1-normal"))
    vac = next(c for c in run["checks_completed"] if c["kind"] == "verify_authorized_change")
    assert vac["outcome"] == "pass"
    assert run["report"]["risk"] == "no_action"


def db_path():
    from pathlib import Path

    from app.config import get_settings

    return Path(get_settings().data_dir) / "eager.db"
