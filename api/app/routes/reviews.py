"""Human review of ticket drafts. The HTTP face of the approval policy gate (G7).

All validation happens in app.policy.gate before any side effect.
"""

from fastapi import APIRouter, Depends, Header

from app.auth import current_user
from app.guardrails.ratelimit import check_rate
from app.models import ReviewRequest, ReviewResponse, User
from app.policy.gate import handle_review

router = APIRouter(prefix="/cases/{case_id}/reviews", tags=["reviews"])


@router.post("", status_code=202, response_model=ReviewResponse)
def submit_review(
    case_id: str,
    body: ReviewRequest,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=8, max_length=128),
    user: User = Depends(current_user),
) -> ReviewResponse:
    """403 / 404 / 409 / 422 per AGENTS.md; 202 once the decision is recorded."""
    check_rate(user.id, "review")
    return handle_review(case_id, body, idempotency_key, user)
