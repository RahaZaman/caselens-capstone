"""Case endpoints."""

from fastapi import APIRouter, Depends

from app import services
from app.auth import current_user, require_case_access
from app.models import CaseDetail, CaseSummary, CreateCaseRequest, CreateCaseResponse, User

router = APIRouter(prefix="/cases", tags=["cases"])


@router.get("", response_model=list[CaseSummary])
def list_cases(user: User = Depends(current_user)) -> list[CaseSummary]:
    """Cases where the user is owner or assigned reviewer."""
    return services.list_cases(user)


@router.post("", status_code=201, response_model=CreateCaseResponse)
def create_case(body: CreateCaseRequest, user: User = Depends(current_user)) -> CreateCaseResponse:
    """Create a case owned by the user; the reviewer is the user (role=reviewer) or the demo reviewer."""
    return CreateCaseResponse(case_id=services.create_case(body.title, user), status="open")


@router.get("/{case_id}", response_model=CaseDetail)
def get_case(case_id: str, user: User = Depends(current_user)) -> CaseDetail:
    """404 (not 403) when the user cannot access the case."""
    return services.case_detail(require_case_access(case_id, user))
