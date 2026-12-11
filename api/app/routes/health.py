from fastapi import APIRouter

from app import db

router = APIRouter(tags=["health"])


@router.get("/health")
def health() -> dict[str, str]:
    """Liveness probe used by docker compose; also proves the database is reachable."""
    db.query_one("SELECT 1")
    return {"status": "ok"}
