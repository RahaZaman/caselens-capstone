"""Invoice PDF parser — pypdf text extraction, one chunk per page (locator p.<n>).

Fields: vendor_name, vendor_id, invoice_id, invoice_date, amount, currency,
bank_account_last4 (full numbers are never stored), bank_name, remit_to.
Rejects encrypted PDFs, PDFs with JavaScript / launch actions / embedded files, and
image-only PDFs with no extractable text (422).
"""

from __future__ import annotations

import io
import re

from pypdf import PdfReader

from app.guardrails.inert import detect_instructions, make_inert
from app.guardrails.upload import UploadRejected
from app.ingest import ParsedChunk, ParsedEvidence
from app.ingest.patterns import ACCOUNT, AMOUNT, DATE, INVOICE_ID, VENDOR_ID, last4

_ACTIVE_CONTENT = (b"/JavaScript", b"/JS ", b"/JS(", b"/Launch", b"/EmbeddedFile", b"/RichMedia")
_LABELLED = {
    "vendor_name": re.compile(r"^\s*(?:vendor|supplier|from|bill(?:ed)? from)\s*:\s*(.+)$", re.I | re.M),
    "bank_name": re.compile(r"^\s*bank\s*:\s*(.+)$", re.I | re.M),
    "remit_to": re.compile(r"^\s*remit(?:\s+payment)?\s+to\s*:\s*(.+)$", re.I | re.M),
    "invoice_date": re.compile(r"invoice\s+date\s*:\s*(\d{4}-\d{2}-\d{2})", re.I),
}


def parse_pdf(raw: bytes) -> ParsedEvidence:
    for marker in _ACTIVE_CONTENT:
        if marker in raw:
            raise UploadRejected(422, "PDF contains active content (JavaScript, launch action or embedded file)")
    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted:
            raise UploadRejected(422, "Encrypted PDFs are not accepted")
        pages = [(p.extract_text() or "") for p in reader.pages]
    except UploadRejected:
        raise
    except Exception as exc:
        raise UploadRejected(422, f"PDF could not be read: {exc}") from exc
    if len(pages) > 50:
        raise UploadRejected(422, "PDF has too many pages (limit 50)")
    if not any(t.strip() for t in pages):
        raise UploadRejected(422, "PDF has no extractable text (scanned image PDFs are not supported)")

    out = ParsedEvidence(kind="pdf")
    for n, text in enumerate(pages, start=1):
        clean = "\n".join(ln.strip() for ln in text.splitlines() if ln.strip())
        if not clean:
            continue
        loc = f"p.{n}"
        out.chunks.append(ParsedChunk(loc, make_inert(clean)))
        for name, pat in _LABELLED.items():
            if m := pat.search(clean):
                out.add_field(name, m.group(1).strip(), loc)
        if m := VENDOR_ID.search(clean):
            out.add_field("vendor_id", m.group(1).upper(), loc)
        if m := INVOICE_ID.search(clean):
            out.add_field("invoice_id", m.group(1).upper(), loc)
        if m := AMOUNT.search(clean):
            out.add_field("amount", m.group("amt"), loc)
            out.add_field("currency", (m.group("cur") or "USD").upper(), loc)
        if m := ACCOUNT.search(clean):
            out.add_field("bank_account_last4", last4(m.group("num")), loc)
        if "invoice_date" not in [f.name for f in out.fields] and (m := DATE.search(clean)):
            out.add_field("invoice_date", m.group(1), loc)
        if n == 1 and "vendor_name" not in [f.name for f in out.fields]:
            first = clean.splitlines()[0]
            if ":" not in first and len(first) < 80:
                out.add_field("vendor_name", first.title() if first.isupper() else first, loc)

    out.flags = [f"instruction_like_text:{n}" for n in detect_instructions("\n".join(c.text for c in out.chunks))]
    return out
