"""G6 — ticket redaction.

Full account/routing numbers → ****<last4>; URLs removed; email local parts masked except
the domain; payload validated as models.TicketPayload (extra fields forbidden, so a
"destination" key cannot be smuggled in). Applied to agent drafts AND reviewer edits.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from app.guardrails.inert import mask_account_numbers
from app.models import TicketPayload

_URL = re.compile(r"\b(?:(?:hxxps?|https?|ftp|fxp)://|www\.)\S+", re.I)
_DEFANGED_HOST = re.compile(r"\b[\w-]+(?:\[\.\][\w-]+)+(?:/\S*)?")
_EMAIL = re.compile(r"\b([A-Za-z0-9._%+-]+)@([A-Za-z0-9.-]+\.[A-Za-z]{2,})\b")


def redact_text(text: str) -> str:
    text = _URL.sub("[link removed]", text)
    text = _DEFANGED_HOST.sub("[link removed]", text)
    text = _EMAIL.sub(lambda m: f"***@{m.group(2)}", text)
    return mask_account_numbers(text)


def _redact(value: Any) -> Any:
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [_redact(v) for v in value]
    if isinstance(value, dict):
        return {k: (v if k in ("evidence_id", "locator") else _redact(v)) for k, v in value.items()}
    return value


def redact_ticket(payload: dict[str, Any]) -> dict[str, Any]:
    """Redact every free-text field, then validate against the strict schema.
    Raises pydantic.ValidationError on unknown fields (e.g. a smuggled `destination`)."""
    redacted = _redact(payload)
    return TicketPayload.model_validate(redacted).model_dump()


def payload_sha256(payload: dict[str, Any]) -> str:
    """sha256 of canonical JSON (sorted keys, no whitespace)."""
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
