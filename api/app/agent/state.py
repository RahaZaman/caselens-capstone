"""Graph state (P4). Must be JSON-serializable: it is checkpointed to SQLite after every node."""

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    run_id: str
    case_id: str
    snapshot: list[dict[str, Any]]  # [{evidence_id, sha256}]
    facts: list[dict[str, Any]]  # extracted fields with locators
    plan: list[dict[str, Any]]  # PlannedCheck dicts
    plan_revisions: list[dict[str, Any]]  # {revision, reason, added, dropped}
    check_results: list[dict[str, Any]]
    retrieval_log: list[dict[str, Any]]  # queries, hits, sufficiency judgements
    iterations: int
    started_at: float  # epoch seconds, for RUN_TIMEOUT_S
    report: dict[str, Any] | None
    ticket_version: int | None
    review: dict[str, Any] | None  # last resume value from human_review
    gaps: list[str]
    flags: list[str]  # G3 instruction-like text detected in evidence / the vendor's VR row
    last_check: str
    citation_stats: dict[str, float]
