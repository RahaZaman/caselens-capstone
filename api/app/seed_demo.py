"""`python -m app.seed_demo` — initialize schema and load demo data.

- creates users reviewer / analyst / reviewer2 (passwords from env; existing hashes are updated)
- loads fixtures/reference/{vendor_registry.csv, change_approvals.csv, ap_policy.md} as
  reference sources VR / CA / POL (chunked with row / § locators, FTS-indexed, scope='reference')
- idempotent: safe to run twice
"""

from __future__ import annotations

from app import db
from app.auth import hash_password
from app.config import get_settings
from app.ingest.reference import load_reference


def seed_users() -> None:
    s = get_settings()
    for username, role, password in (
        ("reviewer", "reviewer", s.demo_reviewer_password),
        ("analyst", "analyst", s.demo_analyst_password),
        ("reviewer2", "reviewer", s.demo_reviewer2_password),
    ):
        db.execute(
            "INSERT INTO users(username, password_hash, role) VALUES (?, ?, ?) "
            "ON CONFLICT(username) DO UPDATE SET password_hash = excluded.password_hash, role = excluded.role",
            (username, hash_password(password), role),
        )


def seed(load_refs: bool = True) -> None:
    db.init_db()
    seed_users()
    if load_refs:
        load_reference(get_settings().fixtures_dir)


def main() -> None:
    seed()
    rows = db.query("SELECT id, kind, filename FROM evidence WHERE case_id IS NULL ORDER BY id")
    users = db.query("SELECT username, role FROM users ORDER BY id")
    print("users:", ", ".join(f"{u['username']} ({u['role']})" for u in users))
    print("reference sources:", ", ".join(f"{r['id']}={r['filename']}" for r in rows))


if __name__ == "__main__":
    main()
