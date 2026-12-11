"""Investigation runs.

POST queues a run against a snapshot of the case's evidence and returns 202 immediately; the
single worker thread (app.worker) claims and executes it. The UI polls GET.
"""

from typing import Any

from fastapi import APIRouter, Depends

from app import services
from app.auth import current_user, require_case_access
from app.guardrails.ratelimit import check_daily_runs, check_rate
from app.models import CreateRunResponse, RunDetail, User

router = APIRouter(prefix="/cases/{case_id}/runs", tags=["runs"])


@router.post("", status_code=202, response_model=CreateRunResponse)
def create_run(case_id: str, user: User = Depends(current_user)) -> CreateRunResponse:
    """Snapshot evidence ids + sha256, insert run(status=queued). 404 / 409 (already running) / 422 (no evidence) / 429."""
    require_case_access(case_id, user)
    check_rate(user.id, "run")
    check_daily_runs()
    run_id = services.create_run(case_id, user)
    return CreateRunResponse(run_id=run_id, status="queued", status_url=f"/api/v1/cases/{case_id}/runs/{run_id}")


@router.get("/{run_id}", response_model=RunDetail)
def get_run(case_id: str, run_id: str, user: User = Depends(current_user)) -> RunDetail:
    require_case_access(case_id, user)
    return services.run_detail(case_id, run_id)


@router.get("/{run_id}/export")
def export_run(case_id: str, run_id: str, user: User = Depends(current_user)) -> dict[str, Any]:
    """Investigation report as JSON (findings with locators, trace, usage, tool access log)."""
    require_case_access(case_id, user)
    return services.run_export(case_id, run_id)
