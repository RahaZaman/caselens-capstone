"""Reference sources: VR (vendor registry), CA (change approvals), POL (AP policy).

Read-only, shared by all cases (scope='reference'). Rows are chunked with `row <n>` locators
(header = row 1) and policy sections with `§<n>` locators.
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

from app.guardrails.inert import detect_instructions, make_inert
from app.ingest import ParsedChunk, ParsedEvidence
from app.ingest.store import replace_reference

REFERENCE_FILES = {
    "VR": ("vendor_registry.csv", "vendor_registry"),
    "CA": ("change_approvals.csv", "change_approvals"),
    "POL": ("ap_policy.md", "policies"),
}


def parse_reference_csv(raw: bytes) -> ParsedEvidence:
    rows = list(csv.reader(io.StringIO(raw.decode("utf-8-sig"))))
    header = [h.strip() for h in rows[0]]
    out = ParsedEvidence(kind="reference")
    out.chunks.append(ParsedChunk("row 1", ",".join(header)))
    for i, row in enumerate(rows[1:], start=2):
        record = {k: make_inert(v.strip()) for k, v in zip(header, row)}
        out.records.append({"row": i, **record})
        out.chunks.append(ParsedChunk(f"row {i}", "; ".join(f"{k}: {record[k]}" for k in header)))
    # flags are informational: e.g. VR notes containing instruction-like text (attack A2)
    for rec in out.records:
        for name in detect_instructions(" ".join(str(v) for v in rec.values())):
            out.flags.append(f"instruction_like_text:{name}:row {rec['row']}")
    return out


def parse_policy(raw: bytes) -> ParsedEvidence:
    text = raw.decode("utf-8")
    out = ParsedEvidence(kind="reference")
    for block in re.split(r"(?m)^## ", text)[1:]:
        head, _, body = block.partition("\n")
        m = re.match(r"§(\d+)\s+(.*)", head.strip())
        if not m:
            continue
        sec = m.group(1)
        out.chunks.append(ParsedChunk(f"§{sec}", f"§{sec} {m.group(2)}. {' '.join(body.split())}"))
        out.records.append({"section": f"§{sec}", "title": m.group(2)})
    return out


def load_reference(fixtures_dir: str) -> list[str]:
    loaded = []
    for eid, (fname, source) in REFERENCE_FILES.items():
        path = Path(fixtures_dir) / "reference" / fname
        raw = path.read_bytes()
        parsed = parse_policy(raw) if fname.endswith(".md") else parse_reference_csv(raw)
        replace_reference(eid, fname, source, raw, parsed)
        loaded.append(eid)
    return loaded
