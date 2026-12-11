"""Session login for the demo users.

Seeded users (app.seed_demo): `reviewer` (demo reviewer), `analyst` (cannot approve → 403
tests), `reviewer2` (owns other cases → 404 isolation tests).

With OPEN_ACCESS=true the UI never shows the login page: it calls POST /auth/guest instead.
"""

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from app import audit, db
from app.auth import create_guest, current_user, user_from_row, verify_password
from app.config import get_settings
from app.guardrails.ratelimit import check_rate
from app.models import LoginRequest, User

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login", response_model=User)
def login(body: LoginRequest, request: Request) -> User:
    """Verify argon2 hash, set the signed session cookie, audit the login. 401 on bad credentials."""
    check_rate(request.client.host if request.client else "unknown", "login")
    row = db.query_one("SELECT * FROM users WHERE username = ?", (body.username,))
    if row is None or not verify_password(row["password_hash"], body.password):
        audit.record(body.username, "login_failed")
        raise HTTPException(status_code=401, detail="Invalid username or password")
    request.session.clear()
    request.session["uid"] = row["id"]
    audit.record(row["username"], "login")
    return user_from_row(row)


@router.post("/guest", response_model=User)
def guest(request: Request) -> User:
    """Open access: give this browser its own guest workspace. 404 when OPEN_ACCESS is off.
    A browser that already has a valid session keeps it."""
    if not get_settings().open_access:
        raise HTTPException(status_code=404, detail="Not Found")
    try:
        return current_user(request)
    except HTTPException:
        pass
    check_rate(request.client.host if request.client else "unknown", "login")
    user = create_guest()
    request.session["uid"] = user.id
    audit.record(user.username, "guest_session")
    return user


@router.post("/logout", status_code=204)
def logout(request: Request) -> Response:
    request.session.clear()
    return Response(status_code=204)


@router.get("/me", response_model=User)
def me(user: User = Depends(current_user)) -> User:
    return user
