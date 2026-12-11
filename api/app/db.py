"""SQLite access.

- one connection per thread (autocommit mode), `journal_mode=WAL`, `busy_timeout`, `foreign_keys=ON`
- schema in schema.sql, applied idempotently by init_db()
- transaction() = BEGIN IMMEDIATE … COMMIT / ROLLBACK, re-entrant within a thread
- LangGraph checkpoints use a separate file (settings.checkpoint_db_path) on the same volume
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from app.config import get_settings

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
_local = threading.local()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect() -> sqlite3.Connection:
    path = get_settings().db_path
    conn: sqlite3.Connection | None = getattr(_local, "conn", None)
    if conn is None or getattr(_local, "path", None) != path:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(path, timeout=30, isolation_level=None, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=30000")
        conn.execute("PRAGMA foreign_keys=ON")
        _local.conn = conn
        _local.path = path
        _local.depth = 0
    return conn


def close_thread_connection() -> None:
    conn = getattr(_local, "conn", None)
    if conn is not None:
        conn.close()
        _local.conn = None


def init_db() -> None:
    """Create tables/indexes/FTS5 from schema.sql if missing."""
    conn = connect()
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    Path(get_settings().originals_dir).mkdir(parents=True, exist_ok=True)


@contextmanager
def transaction() -> Iterator[sqlite3.Connection]:
    """BEGIN IMMEDIATE … COMMIT / ROLLBACK. Used by the review gate so review + draft status +
    outbox row commit atomically. Nested calls join the outer transaction."""
    conn = connect()
    depth = getattr(_local, "depth", 0)
    if depth > 0:
        _local.depth = depth + 1
        try:
            yield conn
        finally:
            _local.depth -= 1
        return
    conn.execute("BEGIN IMMEDIATE")
    _local.depth = 1
    try:
        yield conn
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    finally:
        _local.depth = 0


def next_id(conn: sqlite3.Connection, prefix: str, scope: str = "") -> str:
    """Sequential human-readable ids: C17, R3, E2 (per case), REV9."""
    key = f"{prefix}:{scope}"
    row = conn.execute(
        "INSERT INTO counters(name, value) VALUES (?, 1) "
        "ON CONFLICT(name) DO UPDATE SET value = value + 1 RETURNING value",
        (key,),
    ).fetchone()
    return f"{prefix}{row[0]}"


def query(sql: str, params: tuple | list = ()) -> list[sqlite3.Row]:
    return connect().execute(sql, params).fetchall()


def query_one(sql: str, params: tuple | list = ()) -> sqlite3.Row | None:
    return connect().execute(sql, params).fetchone()


def execute(sql: str, params: tuple | list = ()) -> sqlite3.Cursor:
    return connect().execute(sql, params)


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"), default=str)


def loads(text: str | None, default: Any = None) -> Any:
    if text is None:
        return default
    return json.loads(text)
