"""Evidence intake and retrieval.

Upload pipeline: G1 validation (guardrails.upload) → parse (ingest.*, 422 on bad structure) →
store original under /data/originals/<case>/<evidence>.<ext> → chunk with locators → FTS index.
Originals are stored separately from parsed fields and are never served back or executed.
"""

from fastapi import APIRouter, Depends, HTTPException, UploadFile

from app import db, services
from app.auth import current_user, require_case_access
from app.config import get_settings
from app.guardrails.ratelimit import check_rate
from app.guardrails.upload import UploadRejected
from app.models import EvidenceDetail, EvidenceExcerpt, UploadEvidenceResponse, User
from app.retrieval import fts

router = APIRouter(prefix="/cases/{case_id}/evidence", tags=["evidence"])


@router.post("", status_code=201, response_model=UploadEvidenceResponse)
async def upload_evidence(case_id: str, file: UploadFile, user: User = Depends(current_user)) -> UploadEvidenceResponse:
    """One multipart file. 404 case access, 413 too large, 415 unsupported type,
    422 structurally invalid, 429 rate limited."""
    require_case_access(case_id, user)
    check_rate(user.id, "upload")
    raw = await file.read(get_settings().max_upload_bytes + 1)  # never buffer more than limit + 1
    try:
        out = services.upload(case_id, file.filename or "upload", raw, user.username)
    except UploadRejected as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.detail) from exc
    return UploadEvidenceResponse(**out)


@router.get("/{evidence_id}", response_model=EvidenceDetail | EvidenceExcerpt)
def get_evidence(case_id: str, evidence_id: str, locator: str | None = None,
                 user: User = Depends(current_user)) -> EvidenceDetail | EvidenceExcerpt:
    """Without `locator`: full detail (fields + chunks). With `locator`: the cited excerpt only.
    Also serves reference sources (VR / CA / POL). Text is always inert."""
    require_case_access(case_id, user)
    is_ref = evidence_id in ("VR", "CA", "POL")
    if locator is not None:
        hit = fts.read_record(case_id, evidence_id, locator)
        if hit is None:
            raise HTTPException(404, "Excerpt not found")
        return EvidenceExcerpt(evidence_id=evidence_id, locator=locator, text=hit.text)
    row = db.query_one("SELECT * FROM evidence WHERE case_id IS NULL AND id = ?", (evidence_id,)) if is_ref else \
        db.query_one("SELECT * FROM evidence WHERE case_id = ? AND id = ?", (case_id, evidence_id))
    if row is None:
        raise HTTPException(404, "Evidence not found")
    chunks = db.query(
        "SELECT locator, text FROM chunks WHERE evidence_id = ? AND " + ("scope = 'reference'" if is_ref else "scope = 'case' AND case_id = ?")
        + " ORDER BY id", (evidence_id,) if is_ref else (evidence_id, case_id))
    parsed = db.loads(row["parsed_json"], {})
    return EvidenceDetail(
        evidence_id=row["id"], kind=row["kind"], filename=row["filename"], sha256=row["sha256"], size=row["size"],
        created_at=row["created_at"], fields=parsed.get("fields", []),
        chunks=[{"locator": c["locator"], "text": c["text"]} for c in chunks], flags=db.loads(row["flags_json"], []),
    )
