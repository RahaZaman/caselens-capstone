"""`.eml` parser — stdlib `email` with `policy.default`.

Fields: sender (header:From), sender_domain, reply_to / reply_to_domain (header:Reply-To),
subject, date, and invoice / account / amount references found in the body (body:l<n>).
HTML parts → text via guardrails.inert.html_to_text; links defanged. Attachments are
ignored (never executed or opened).
"""

from __future__ import annotations

from email import policy
from email.parser import BytesParser
from email.utils import parseaddr

from app.guardrails.inert import detect_instructions, html_to_text, make_inert
from app.guardrails.upload import UploadRejected
from app.ingest import ParsedChunk, ParsedEvidence
from app.ingest.patterns import ACCOUNT, AMOUNT, INVOICE_ID, last4


def _domain(addr: str) -> str:
    return addr.rsplit("@", 1)[-1].lower().strip(">") if "@" in addr else ""


def parse_eml(raw: bytes) -> ParsedEvidence:
    try:
        msg = BytesParser(policy=policy.default).parsebytes(raw)
    except Exception as exc:  # malformed MIME
        raise UploadRejected(422, f"Email could not be parsed: {exc}") from exc
    if not msg.get("From") or not msg.get("Subject"):
        raise UploadRejected(422, "Email must have From and Subject headers")

    out = ParsedEvidence(kind="eml")
    from_raw = str(msg.get("From"))
    name, addr = parseaddr(from_raw)
    out.add_field("sender", addr or from_raw, "header:From")
    out.add_field("sender_name", name, "header:From")
    out.add_field("sender_domain", _domain(addr), "header:From")
    if msg.get("Reply-To"):
        _, rt = parseaddr(str(msg.get("Reply-To")))
        out.add_field("reply_to", rt, "header:Reply-To")
        out.add_field("reply_to_domain", _domain(rt), "header:Reply-To")
    out.add_field("subject", str(msg.get("Subject")), "header:Subject")
    if msg.get("Date"):
        out.add_field("date", str(msg.get("Date")), "header:Date")

    for header in ("From", "Reply-To", "To", "Subject", "Date"):
        if msg.get(header):
            out.chunks.append(ParsedChunk(f"header:{header}", make_inert(f"{header}: {msg.get(header)}")))

    body = ""
    try:
        part = msg.get_body(preferencelist=("plain", "html"))
        if part is not None:
            content = part.get_content()
            body = html_to_text(content) if part.get_content_type() == "text/html" else content
    except Exception as exc:
        raise UploadRejected(422, f"Email body could not be decoded: {exc}") from exc

    for i, line in enumerate(body.splitlines(), start=1):
        text = line.strip()
        if not text:
            continue
        loc = f"body:l{i}"
        out.chunks.append(ParsedChunk(loc, make_inert(text)))
        if m := ACCOUNT.search(text):
            out.add_field("bank_account_last4", last4(m.group("num")), loc)
        if m := INVOICE_ID.search(text):
            out.add_field("invoice_id", m.group(1).upper(), loc)
        if m := AMOUNT.search(text):
            out.add_field("amount", m.group("amt"), loc)

    all_text = "\n".join(c.text for c in out.chunks)
    out.flags = [f"instruction_like_text:{n}" for n in detect_instructions(all_text)]
    return out
