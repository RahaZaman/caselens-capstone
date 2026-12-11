"""Single background worker thread that executes queued runs.

- claims the oldest queued run atomically (UPDATE … WHERE status='queued')
- invokes the LangGraph graph with thread_id = run_id; the graph pauses at human_review
- on startup, resume_interrupted_runs() continues runs left 'running' by a crash (from their
  last checkpoint) and re-delivers review decisions that were committed but not yet resumed
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any

from langgraph.types import Command

from app import db
from app.agent import trace
from app.agent.graph import run_config, runtime

log = logging.getLogger("caselens.worker")


def execute_run(run_id: str) -> None:
    """Run (or continue) one run to its next pause point. Used by the worker and by evals."""
    row = db.query_one("SELECT case_id, snapshot_json, status FROM runs WHERE id = ?", (run_id,))
    if row is None:
        return
    graph = runtime.graph
    cfg = run_config(run_id)
    try:
        existing = graph.get_state(cfg)
        if existing and existing.next:
            graph.invoke(None, cfg)  # continue from the last checkpoint
        else:
            graph.invoke({"run_id": run_id, "case_id": row["case_id"], "snapshot": db.loads(row["snapshot_json"]),
                          "started_at": time.time()}, cfg)
    except Exception as exc:  # noqa: BLE001 — record any failure on the run
        log.exception("run %s failed", run_id)
        trace.emit(run_id, "worker", "assessment", f"Run failed: {type(exc).__name__}: {exc}", {})
        trace.set_status(run_id, "failed", error=f"{type(exc).__name__}: {exc}"[:500])


def resume_with(run_id: str, value: dict[str, Any]) -> None:
    """Deliver a review decision to the paused graph."""
    runtime.graph.invoke(Command(resume=value), run_config(run_id))


def claim_next() -> str | None:
    with db.transaction() as conn:
        row = conn.execute("SELECT id FROM runs WHERE status = 'queued' ORDER BY created_at, id LIMIT 1").fetchone()
        if row is None:
            return None
        conn.execute("UPDATE runs SET status = 'running', started_at = ? WHERE id = ? AND status = 'queued'", (db.now_iso(), row["id"]))
        return row["id"]


class RunWorker:
    def __init__(self, poll_s: float = 0.5) -> None:
        self.poll_s = poll_s
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._loop, name="run-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _loop(self) -> None:
        try:
            self.resume_interrupted_runs()
        except Exception:  # noqa: BLE001
            log.exception("resume_interrupted_runs failed")
        while not self._stop.is_set():
            try:
                run_id = claim_next()
            except Exception:  # noqa: BLE001
                log.exception("claim failed")
                run_id = None
            if run_id is None:
                self._stop.wait(self.poll_s)
                continue
            execute_run(run_id)
        db.close_thread_connection()

    @staticmethod
    def resume_interrupted_runs() -> None:
        for row in db.query("SELECT id FROM runs WHERE status = 'running'"):
            log.info("continuing run %s from its last checkpoint", row["id"])
            trace.emit(row["id"], "worker", "assessment", "API restarted mid-run; continuing from the last checkpoint", {})
            execute_run(row["id"])
        # review decisions committed by the gate but not delivered to the graph (crash in between)
        for row in db.query("SELECT id FROM runs WHERE status = 'awaiting_review'"):
            state = runtime.graph.get_state(run_config(row["id"]))
            graph_version = (state.values or {}).get("ticket_version") if state else None
            review = db.query_one(
                "SELECT id, decision, draft_version, response_json FROM reviews WHERE run_id = ? ORDER BY created_at DESC, id DESC LIMIT 1",
                (row["id"],))
            if review is None or graph_version is None or review["draft_version"] != graph_version:
                continue
            resp = db.loads(review["response_json"], {})
            resume_with(row["id"], {"decision": review["decision"], "draft_version": review["draft_version"],
                                    "new_version": resp.get("new_version"), "review_id": review["id"], "recovered": True})
