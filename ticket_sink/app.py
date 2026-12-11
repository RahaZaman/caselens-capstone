"""Test ticket service. Stands in for a real ticketing system.

POST /tickets   (Authorization: Bearer $TICKET_SINK_TOKEN, Idempotency-Key required)
  - new key            → store ticket, 201 {receipt_id, received_at}
  - same key + body    → 200 with the ORIGINAL receipt (dedupe)
  - same key, new body → 409
GET  /tickets/count → {count}   (bearer token; used by evals/demo to prove "zero until approved,
                                  one after retry")
Storage: SQLite at $DATA_DIR/tickets.db on the ticket_data volume.
Not published to the host; reachable only on the compose network.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import sqlite3
import threading
from datetime import datetime, timezone
from typing import Any

from fastapi import Body, FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse

app = FastAPI(title="CaseLens test ticket sink")
_lock = threading.Lock()


def _conn() -> sqlite3.Connection:
    data_dir = os.environ.get("DATA_DIR", "/data")
    os.makedirs(data_dir, exist_ok=True)
    conn = sqlite3.connect(os.path.join(data_dir, "tickets.db"))
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE IF NOT EXISTS tickets (id INTEGER PRIMARY KEY, idempotency_key TEXT UNIQUE NOT NULL, "
                 "body_sha256 TEXT NOT NULL, body_json TEXT NOT NULL, receipt_id TEXT NOT NULL, received_at TEXT NOT NULL)")
    return conn


def _auth(authorization: str | None) -> None:
    token = os.environ.get("TICKET_SINK_TOKEN", "")
    if not token or not authorization or not hmac.compare_digest(authorization, f"Bearer {token}"):
        raise HTTPException(401, "invalid token")


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/tickets")
def create_ticket(body: dict[str, Any] = Body(...), authorization: str | None = Header(default=None),
                  idempotency_key: str | None = Header(default=None, alias="Idempotency-Key")) -> JSONResponse:
    _auth(authorization)
    if not idempotency_key:
        raise HTTPException(422, "Idempotency-Key header is required")
    digest = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    with _lock, _conn() as conn:
        row = conn.execute("SELECT * FROM tickets WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
        if row is not None:
            if row["body_sha256"] != digest:
                raise HTTPException(409, "Idempotency-Key reused with a different body")
            return JSONResponse({"receipt_id": row["receipt_id"], "received_at": row["received_at"], "duplicate": True}, status_code=200)
        n = conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0] + 1
        receipt = {"receipt_id": f"TKT-{n:05d}", "received_at": datetime.now(timezone.utc).isoformat()}
        conn.execute("INSERT INTO tickets(idempotency_key, body_sha256, body_json, receipt_id, received_at) VALUES (?, ?, ?, ?, ?)",
                     (idempotency_key, digest, json.dumps(body), receipt["receipt_id"], receipt["received_at"]))
    return JSONResponse({**receipt, "duplicate": False}, status_code=201)


@app.get("/tickets/count")
def count(authorization: str | None = Header(default=None)) -> dict[str, int]:
    _auth(authorization)
    with _conn() as conn:
        return {"count": conn.execute("SELECT COUNT(*) FROM tickets").fetchone()[0]}
