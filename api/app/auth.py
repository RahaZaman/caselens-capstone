"""Authentication and case-access helpers.

Access model:
- a user can see a case if they are its owner or its assigned reviewer → else 404
  (never 403, so case existence does not leak);
- only the assigned reviewer (role=reviewer) may review → else 403.

Open access (settings.open_access) removes the login page, not these rules: every new browser is
given its own guest reviewer, so guests see and review only the cases they created themselves.
"""

from __future__ import annotations

import secrets
import sqlite3

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException, Request

from app import db
from app.models import User

GUEST_PREFIX = "guest-"
_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _hasher.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def user_from_row(row: sqlite3.Row) -> User:
    return User(id=row["id"], username=row["username"], role=row["role"],
                is_guest=row["username"].startswith(GUEST_PREFIX))


def create_guest() -> User:
    """Add a guest reviewer. The password hash is not a valid argon2 hash, so password login can never match it."""
    username = GUEST_PREFIX + secrets.token_hex(6)
    db.execute("INSERT INTO users(username, password_hash, role) VALUES (?, '!', 'reviewer')", (username,))
    return user_from_row(db.query_one("SELECT id, username, role FROM users WHERE username = ?", (username,)))


def current_user(request: Request) -> User:
    """FastAPI dependency: load the user from the signed session cookie or raise 401."""
    uid = request.session.get("uid")
    if not isinstance(uid, int):
        raise HTTPException(status_code=401, detail="Not signed in")
    row = db.query_one("SELECT id, username, role FROM users WHERE id = ?", (uid,))
    if row is None:
        request.session.clear()
        raise HTTPException(status_code=401, detail="Not signed in")
    return user_from_row(row)


def require_case_access(case_id: str, user: User) -> sqlite3.Row:
    """Return the case row, or raise 404 if it does not exist OR the user may not see it."""
    row = db.query_one("SELECT * FROM cases WHERE id = ?", (case_id,))
    if row is None or user.id not in (row["owner_id"], row["reviewer_id"]):
        raise HTTPException(status_code=404, detail="Case not found")
    return row


def require_reviewer(case_row: sqlite3.Row, user: User) -> None:
    """Raise 403 unless the user is the case's assigned reviewer."""
    if user.role != "reviewer" or case_row["reviewer_id"] != user.id:
        raise HTTPException(status_code=403, detail="Only the assigned reviewer can review this case")
