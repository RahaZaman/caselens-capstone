"""Run trace + usage bookkeeping shared by graph nodes, the review gate and the worker."""

from __future__ import annotations

from typing import Any

from app import db
from app.llm.base import LLMUsage
from app.llm.pricing import cost_usd
from app.observability import log_event


def emit(run_id: str, node: str, type_: str, summary: str, payload: dict[str, Any] | None = None) -> None:
    with db.transaction() as conn:
        seq = conn.execute("SELECT COALESCE(MAX(seq), 0) + 1 FROM run_events WHERE run_id = ?", (run_id,)).fetchone()[0]
        conn.execute(
            "INSERT INTO run_events(run_id, seq, ts, node, type, summary, payload_json) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (run_id, seq, db.now_iso(), node, type_, summary[:1000], db.dumps(payload or {})),
        )
    extra = {k: payload[k] for k in ("guardrail", "cost_usd", "input_tokens", "output_tokens", "step") if payload and k in payload}
    log_event(event="run_event", run_id=run_id, node=node, event_type=type_, summary=summary[:300], **extra)


def record_llm(run_id: str, node: str, step: str, usage: LLMUsage, model_id: str) -> None:
    cost = cost_usd(model_id, usage.input_tokens, usage.output_tokens, usage.cache_read_tokens)
    db.execute(
        "UPDATE runs SET llm_calls = llm_calls + 1, input_tokens = input_tokens + ?, output_tokens = output_tokens + ?, "
        "cost_usd = cost_usd + ? WHERE id = ?",
        (usage.input_tokens + usage.cache_read_tokens + usage.cache_write_tokens, usage.output_tokens, cost, run_id),
    )
    emit(run_id, node, "llm_call", f"{step}: {usage.input_tokens} in / {usage.output_tokens} out tokens",
         {"step": step, "model": model_id, "input_tokens": usage.input_tokens, "output_tokens": usage.output_tokens,
          "cache_read_tokens": usage.cache_read_tokens, "cache_write_tokens": usage.cache_write_tokens, "cost_usd": round(cost, 6)})


def publish(run_id: str, **fields: Any) -> None:
    """Merge fields into runs.result_json so the UI can poll progress mid-run."""
    with db.transaction() as conn:
        row = conn.execute("SELECT result_json FROM runs WHERE id = ?", (run_id,)).fetchone()
        current = db.loads(row["result_json"], {}) if row else {}
        current.update(fields)
        conn.execute("UPDATE runs SET result_json = ? WHERE id = ?", (db.dumps(current), run_id))


def set_status(run_id: str, status: str, error: str | None = None) -> None:
    if status in ("completed", "failed"):
        db.execute("UPDATE runs SET status = ?, error = COALESCE(?, error), finished_at = ? WHERE id = ?",
                   (status, error, db.now_iso(), run_id))
    else:
        db.execute("UPDATE runs SET status = ?, error = COALESCE(?, error) WHERE id = ?", (status, error, run_id))
