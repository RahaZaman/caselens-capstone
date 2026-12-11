"""Transactional outbox dispatcher (guardrail G7/G9).

The ONLY code path that talks to ticket-sink. The URL and token come from server config; the
model and the reviewer never supply them.

Loop: pick queued rows whose next attempt is due → re-check that the payload hash still equals
the approved draft's hash → POST with Authorization + Idempotency-Key → mark delivered and
store the receipt, or back off and retry. Because the key is stable per approved draft and the
sink dedupes on it, retries after a timeout yield exactly one ticket.
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx

from app import audit, db
from app.agent import trace
from app.config import get_settings
from app.guardrails.redact import payload_sha256

log = logging.getLogger("caselens.outbox")
MAX_ATTEMPTS = 8


_METADATA_IDENTITY = "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/identity"
_id_token: tuple[str, float] | None = None


def _cloud_run_id_token(audience: str) -> str:
    """Google-signed ID token for calling a Cloud Run service that requires IAM (roles/run.invoker).
    Fetched from the metadata server of the api's own service account and cached for 50 minutes."""
    global _id_token
    import time

    if _id_token and _id_token[1] > time.time():
        return _id_token[0]
    resp = httpx.get(_METADATA_IDENTITY, params={"audience": audience}, headers={"Metadata-Flavor": "Google"}, timeout=5.0)
    resp.raise_for_status()
    _id_token = (resp.text, time.time() + 50 * 60)
    return resp.text


def _later(seconds: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat()


class OutboxDispatcher:
    def __init__(self, client: Any | None = None, poll_s: float = 2.0) -> None:
        self.client = client
        self.poll_s = poll_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def _http(self) -> Any:
        if self.client is None:
            self.client = httpx.Client(timeout=10.0)
        return self.client

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="outbox", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.deliver_once()
            except Exception:  # noqa: BLE001
                log.exception("outbox pass failed")
            self._stop.wait(self.poll_s)
        db.close_thread_connection()

    def deliver_once(self) -> int:
        """One pass over due rows. Returns the number delivered."""
        s = get_settings()
        delivered = 0
        rows = db.query(
            "SELECT * FROM outbox WHERE status = 'queued' AND (next_attempt_at IS NULL OR next_attempt_at <= ?) ORDER BY id",
            (db.now_iso(),),
        )
        for row in rows:
            draft = db.query_one("SELECT status, payload_sha256 FROM ticket_drafts WHERE run_id = ? AND version = ?",
                                 (row["run_id"], row["draft_version"]))
            payload = db.loads(row["payload_json"])
            if draft is None or draft["status"] != "approved" or draft["payload_sha256"] != row["payload_sha256"] \
                    or payload_sha256(payload) != row["payload_sha256"]:
                db.execute("UPDATE outbox SET status = 'failed', last_error = ?, updated_at = ? WHERE id = ?",
                           ("payload hash does not match the approved draft", db.now_iso(), row["id"]))
                trace.emit(row["run_id"], "outbox", "guardrail", "G7 blocked delivery: payload hash does not match the approved draft",
                           {"guardrail": "G7"})
                continue
            attempts = row["attempts"] + 1
            try:
                headers = {"Authorization": f"Bearer {s.ticket_sink_token}", "Idempotency-Key": row["idempotency_key"]}
                if s.ticket_sink_audience:
                    # Cloud Run: IAM token goes in X-Serverless-Authorization so the app-level
                    # bearer token can keep using Authorization.
                    headers["X-Serverless-Authorization"] = f"Bearer {_cloud_run_id_token(s.ticket_sink_audience)}"
                resp = self._http().post(s.ticket_sink_url, json=payload, headers=headers)
                if resp.status_code in (200, 201):
                    receipt = resp.json()
                    db.execute("UPDATE outbox SET status = 'delivered', attempts = ?, receipt_json = ?, last_error = NULL, updated_at = ? WHERE id = ?",
                               (attempts, db.dumps(receipt), db.now_iso(), row["id"]))
                    trace.emit(row["run_id"], "outbox", "submission",
                               f"Ticket v{row['draft_version']} delivered (receipt {receipt.get('receipt_id')}, attempt {attempts})",
                               {"receipt": receipt, "attempts": attempts})
                    audit.record("outbox", "ticket_delivered", None, run_id=row["run_id"], receipt=receipt)
                    delivered += 1
                    continue
                error = f"HTTP {resp.status_code}: {resp.text[:200]}"
            except httpx.HTTPError as exc:
                error = f"{type(exc).__name__}: {exc}"
            status = "failed" if attempts >= MAX_ATTEMPTS else "queued"
            db.execute("UPDATE outbox SET status = ?, attempts = ?, last_error = ?, next_attempt_at = ?, updated_at = ? WHERE id = ?",
                       (status, attempts, error, _later(min(60, 2 ** attempts)), db.now_iso(), row["id"]))
            trace.emit(row["run_id"], "outbox", "submission", f"Delivery attempt {attempts} failed ({error}); "
                       + ("giving up" if status == "failed" else "will retry"), {"attempts": attempts, "error": error})
        return delivered
