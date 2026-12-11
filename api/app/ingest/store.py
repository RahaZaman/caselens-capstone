"""Persist an upload: original bytes to /data/originals/<case>/<evidence>.<ext>, parsed record to
`evidence`, chunks to `chunks` + `chunks_fts`. Also loads reference sources (VR / CA / POL)."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path

from app import db
from app.config import get_settings
from app.ingest import ParsedEvidence
from app.ingest.csvfile import parse_csv
from app.ingest.eml import parse_eml
from app.ingest.pdf import parse_pdf

PARSERS = {"eml": parse_eml, "pdf": parse_pdf, "csv": parse_csv}
SOURCE_FOR_KIND = {"eml": "case_evidence", "pdf": "case_evidence", "csv": "transactions"}


def parse(kind: str, raw: bytes) -> ParsedEvidence:
    return PARSERS[kind](raw)


def _insert_chunks(conn: sqlite3.Connection, case_id: str | None, evidence_id: str, source: str, parsed: ParsedEvidence) -> None:
    scope = "reference" if case_id is None else "case"
    for ch in parsed.chunks:
        cur = conn.execute(
            "INSERT INTO chunks(case_id, scope, evidence_id, source, locator, text) VALUES (?, ?, ?, ?, ?, ?)",
            (case_id, scope, evidence_id, source, ch.locator, ch.text),
        )
        conn.execute("INSERT INTO chunks_fts(rowid, text) VALUES (?, ?)", (cur.lastrowid, ch.text))


def store_evidence(case_id: str, filename: str, raw: bytes, parsed: ParsedEvidence) -> str:
    sha = hashlib.sha256(raw).hexdigest()
    with db.transaction() as conn:
        evidence_id = db.next_id(conn, "E", scope=case_id)
        folder = Path(get_settings().originals_dir) / case_id
        folder.mkdir(parents=True, exist_ok=True)
        original = folder / f"{evidence_id}.{parsed.kind}"
        original.write_bytes(raw)
        conn.execute(
            "INSERT INTO evidence(id, case_id, kind, filename, sha256, size, original_path, parsed_json, flags_json, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (evidence_id, case_id, parsed.kind, filename, sha, len(raw), str(original),
             db.dumps(parsed.to_parsed_json()), db.dumps(parsed.flags), db.now_iso()),
        )
        _insert_chunks(conn, case_id, evidence_id, SOURCE_FOR_KIND[parsed.kind], parsed)
    return evidence_id


def replace_reference(evidence_id: str, filename: str, source: str, raw: bytes, parsed: ParsedEvidence) -> None:
    """(Re)load a reference source. Idempotent: old chunks are removed from FTS first."""
    with db.transaction() as conn:
        for row in conn.execute("SELECT id, text FROM chunks WHERE scope='reference' AND evidence_id = ?", (evidence_id,)).fetchall():
            conn.execute("INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES ('delete', ?, ?)", (row["id"], row["text"]))
        conn.execute("DELETE FROM chunks WHERE scope='reference' AND evidence_id = ?", (evidence_id,))
        conn.execute("DELETE FROM evidence WHERE case_id IS NULL AND id = ?", (evidence_id,))
        conn.execute(
            "INSERT INTO evidence(id, case_id, kind, filename, sha256, size, original_path, parsed_json, flags_json, created_at) "
            "VALUES (?, NULL, 'reference', ?, ?, ?, NULL, ?, ?, ?)",
            (evidence_id, filename, hashlib.sha256(raw).hexdigest(), len(raw),
             db.dumps(parsed.to_parsed_json()), db.dumps(parsed.flags), db.now_iso()),
        )
        _insert_chunks(conn, None, evidence_id, source, parsed)
