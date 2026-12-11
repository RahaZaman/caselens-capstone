"""API contract (request/response DTOs).

This file IS the contract between the FastAPI backend and `web/src/api/types.ts`.
Change both together. Internal agent/state types live in `app/agent/state.py`.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------- enums

Role = Literal["reviewer", "analyst"]
CaseStatus = Literal["open", "investigating", "awaiting_review", "closed"]
EvidenceKind = Literal["eml", "pdf", "csv", "reference"]
RunStatus = Literal["queued", "running", "awaiting_review", "completed", "failed"]
CheckKind = Literal[
    "vendor_identity",
    "sender_domain",
    "bank_account_match",
    "amount_history",
    "duplicate_invoice",
    "verify_authorized_change",
]
CheckOutcome = Literal["pending", "pass", "fail", "inconclusive", "skipped"]
Risk = Literal["escalate", "no_action", "insufficient_evidence"]
EventType = Literal[
    "plan",
    "plan_revision",
    "check",
    "retrieval_query",
    "retrieval_result",
    "assessment",
    "guardrail",
    "llm_call",
    "budget",
    "interrupt",
    "review",
    "submission",
]
DraftStatus = Literal["pending", "superseded", "approved", "rejected"]
Decision = Literal["approve", "edit", "reject"]
SubmissionStatus = Literal["none", "queued", "delivered", "failed"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------------- auth

class LoginRequest(StrictModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class User(BaseModel):
    id: int
    username: str
    role: Role
    is_guest: bool = False


# ---------------------------------------------------------------- cases

class CreateCaseRequest(StrictModel):
    title: str = Field(min_length=1, max_length=200)


class CreateCaseResponse(BaseModel):
    case_id: str
    status: CaseStatus


class CaseSummary(BaseModel):
    case_id: str
    title: str
    status: CaseStatus
    created_at: datetime
    evidence_count: int
    latest_run_status: RunStatus | None = None


# ---------------------------------------------------------------- evidence

class Citation(BaseModel):
    evidence_id: str  # E<n> or VR / CA / POL
    locator: str  # "p.1", "row 4", "header:From", "body:l12", "§3"


class ExtractedField(BaseModel):
    name: str  # sender, reply_to, invoice_id, amount, bank_account_last4, ...
    value: str
    locator: str


class EvidenceItem(BaseModel):
    evidence_id: str
    kind: EvidenceKind
    filename: str
    sha256: str
    size: int
    created_at: datetime


class EvidenceChunk(BaseModel):
    locator: str
    text: str  # inert text: HTML stripped, links defanged


class EvidenceDetail(EvidenceItem):
    fields: list[ExtractedField]
    chunks: list[EvidenceChunk]
    flags: list[str] = []  # e.g. "instruction_like_text" from the G3 detector


class EvidenceExcerpt(BaseModel):
    evidence_id: str
    locator: str
    text: str


class UploadEvidenceResponse(BaseModel):
    evidence_id: str
    kind: EvidenceKind
    filename: str
    sha256: str
    size: int


class RunSummary(BaseModel):
    run_id: str
    status: RunStatus
    created_at: datetime
    risk: Risk | None = None


class CaseDetail(BaseModel):
    case_id: str
    title: str
    status: CaseStatus
    owner: str
    reviewer: str
    created_at: datetime
    evidence: list[EvidenceItem]
    reference_sources: list[EvidenceItem]
    runs: list[RunSummary]


# ---------------------------------------------------------------- runs

class CreateRunResponse(BaseModel):
    run_id: str
    status: RunStatus
    status_url: str


class PlannedCheck(BaseModel):
    check_id: str
    kind: CheckKind
    rationale: str
    status: CheckOutcome
    added_by_revision: int | None = None  # revision number that inserted it, if any


class CheckResult(BaseModel):
    check_id: str
    kind: CheckKind
    outcome: CheckOutcome
    detail: str
    citations: list[Citation]


class RunEvent(BaseModel):
    seq: int
    ts: datetime
    node: str
    type: EventType
    summary: str
    payload: dict[str, Any] = {}


class Claim(BaseModel):
    claim_id: str
    text: str
    asserted_value: str | None = None
    citations: list[Citation]
    supported: bool  # result of the G5 citation verifier


class Unknown(BaseModel):
    text: str
    reason: str  # "no_record_found", "budget_exhausted", "unsupported_by_citation", ...


class Report(BaseModel):
    risk: Risk
    summary: str
    findings: list[Claim]
    counterevidence: list[Claim]
    unknowns: list[Unknown]


class TicketFinding(BaseModel):
    text: str
    citations: list[Citation]


class TicketPayload(StrictModel):
    """Redacted ticket body. Note: no destination field — it is fixed in server config."""

    title: str = Field(max_length=200)
    severity: Literal["low", "medium", "high"]
    vendor_name: str
    invoice_id: str
    amount: str
    currency: str
    summary: str = Field(max_length=4000)
    findings: list[TicketFinding]
    recommended_action: str = Field(max_length=1000)


class Submission(BaseModel):
    status: SubmissionStatus
    receipt_id: str | None = None
    delivered_at: datetime | None = None
    attempts: int = 0


class TicketDraft(BaseModel):
    run_id: str
    version: int
    status: DraftStatus
    created_by: str  # "agent" or reviewer username
    created_at: datetime
    payload: TicketPayload
    payload_sha256: str
    destination: str  # display only (server config)
    submission: Submission


class Usage(BaseModel):
    llm_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: float


class Budget(BaseModel):
    iterations_used: int
    max_iterations: int
    elapsed_s: float
    timeout_s: int


class RunDetail(BaseModel):
    run_id: str
    case_id: str
    status: RunStatus
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    plan: list[PlannedCheck]
    checks_completed: list[CheckResult]
    unresolved_questions: list[str]
    events: list[RunEvent]
    report: Report | None = None
    ticket: TicketDraft | None = None  # latest version
    ticket_versions: list[TicketDraft] = []
    usage: Usage
    budget: Budget
    error: str | None = None


# ---------------------------------------------------------------- reviews

class TicketEdits(StrictModel):
    title: str | None = Field(default=None, max_length=200)
    severity: Literal["low", "medium", "high"] | None = None
    summary: str | None = Field(default=None, max_length=4000)
    recommended_action: str | None = Field(default=None, max_length=1000)


class ReviewRequest(StrictModel):
    run_id: str
    draft_version: int = Field(ge=1)
    decision: Decision
    edits: TicketEdits | None = None  # required iff decision == "edit"
    comment: str | None = Field(default=None, max_length=2000)


class ReviewResponse(BaseModel):
    review_id: str
    decision: Decision
    draft_version: int
    new_version: int | None = None  # set when decision == "edit"
    submission_status: SubmissionStatus


class ErrorResponse(BaseModel):
    detail: str
