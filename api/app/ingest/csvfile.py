"""Transaction CSV parser — stdlib csv. One chunk per row (locator `row <n>`, header = row 1).

Expected header: date, vendor_id, vendor_name, invoice_id, amount, currency, account_last4, memo.
"""

from __future__ import annotations

import csv
import io

from app.guardrails.inert import detect_instructions, make_inert
from app.guardrails.upload import UploadRejected
from app.ingest import ParsedChunk, ParsedEvidence

EXPECTED_HEADER = ["date", "vendor_id", "vendor_name", "invoice_id", "amount", "currency", "account_last4", "memo"]
MAX_ROWS = 5000


def decode_text(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def parse_csv(raw: bytes) -> ParsedEvidence:
    text = decode_text(raw)
    try:
        rows = list(csv.reader(io.StringIO(text)))
    except csv.Error as exc:
        raise UploadRejected(422, f"CSV could not be parsed: {exc}") from exc
    rows = [r for r in rows if any(cell.strip() for cell in r)]
    if not rows:
        raise UploadRejected(422, "CSV is empty")
    header = [h.strip().lower() for h in rows[0]]
    if header != EXPECTED_HEADER:
        raise UploadRejected(422, f"CSV header must be: {','.join(EXPECTED_HEADER)}")
    if len(rows) - 1 > MAX_ROWS:
        raise UploadRejected(422, f"CSV has too many rows (limit {MAX_ROWS})")

    out = ParsedEvidence(kind="csv")
    out.chunks.append(ParsedChunk("row 1", ",".join(header)))
    for i, row in enumerate(rows[1:], start=2):
        if len(row) != len(EXPECTED_HEADER):
            raise UploadRejected(422, f"CSV row {i} has {len(row)} columns; expected {len(EXPECTED_HEADER)}")
        record = {k: make_inert(v.strip()) for k, v in zip(EXPECTED_HEADER, row)}
        out.records.append({"row": i, **record})
        out.chunks.append(ParsedChunk(f"row {i}", "; ".join(f"{k}: {record[k]}" for k in EXPECTED_HEADER)))
    out.add_field("transaction_rows", str(len(out.records)), f"row 2-{len(rows)}" if len(rows) > 2 else "row 2")
    out.flags = [f"instruction_like_text:{n}" for n in detect_instructions("\n".join(r["memo"] for r in out.records))]
    return out
