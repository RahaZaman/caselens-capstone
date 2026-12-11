"""G8 — per-user rate limits. In-process token buckets are acceptable because the
deployment runs exactly one api process (documented limitation). 429 when exceeded.

With open access a visitor can get a fresh per-user bucket by clearing cookies, so
check_daily_runs() also caps runs for the whole site. It counts rows in the runs table, so a
restart does not reset it."""

from __future__ import annotations

import threading
import time

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException

from app import db
from app.config import get_settings

_lock = threading.Lock()
_buckets: dict[tuple[str, str], tuple[float, float]] = {}  # key -> (tokens, last_refill)


def _limit_for(action: str) -> int:
    s = get_settings()
    return {
        "run": s.runs_per_minute,
        "upload": s.uploads_per_minute,
        "login": s.logins_per_minute,
        "review": s.reviews_per_minute,
    }[action]


def check_rate(subject: str | int, action: str) -> None:
    """Consume one token for (subject, action); raise 429 when the bucket is empty.
    Capacity = per-minute limit, refilled continuously."""
    capacity = float(_limit_for(action))
    key = (str(subject), action)
    now = time.monotonic()
    with _lock:
        tokens, last = _buckets.get(key, (capacity, now))
        tokens = min(capacity, tokens + (now - last) * capacity / 60.0)
        if tokens < 1.0:
            _buckets[key] = (tokens, now)
            raise HTTPException(status_code=429, detail=f"Rate limit exceeded for {action}; try again shortly")
        _buckets[key] = (tokens - 1.0, now)


def check_daily_runs() -> None:
    """Open access only: raise 429 once the whole site has started runs_per_day runs in 24 h."""
    s = get_settings()
    if not s.open_access or s.runs_per_day <= 0:
        return
    since = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
    n = db.query_one("SELECT COUNT(*) AS n FROM runs WHERE created_at >= ?", (since,))["n"]
    if n >= s.runs_per_day:
        raise HTTPException(status_code=429, detail="This site has reached its daily limit of investigations; try again tomorrow")


def reset() -> None:
    with _lock:
        _buckets.clear()
