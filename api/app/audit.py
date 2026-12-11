"""Append-only audit log. Every login, upload, run, review and delivery is recorded."""

from app import db


def record(actor: str, action: str, case_id: str | None = None, **detail: object) -> None:
    db.execute(
        "INSERT INTO audit_log(ts, actor, action, case_id, detail_json) VALUES (?, ?, ?, ?, ?)",
        (db.now_iso(), actor, action, case_id, db.dumps(detail)),
    )
