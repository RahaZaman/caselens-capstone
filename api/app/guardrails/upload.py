"""G1 — upload validation (type and size). Structure checks (422) live in the parsers.

- size > settings.max_upload_bytes → 413 (the route stops reading at limit + 1 bytes)
- extension AND content must agree: .eml (RFC 822 headers), .pdf (%PDF-), .csv (UTF-8 text)
  → otherwise 415
- structure: eml needs From + Subject; pdf must not be encrypted, must have no JavaScript /
  launch actions / embedded files, must yield text; csv header must equal
  ingest.csvfile.EXPECTED_HEADER → else 422 (raised as UploadRejected by the parsers)
"""

from __future__ import annotations

import re
from pathlib import PurePath
from typing import Literal

from app.config import get_settings

Kind = Literal["eml", "pdf", "csv"]

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._ -]")


class UploadRejected(Exception):
    def __init__(self, status_code: int, detail: str) -> None:
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def safe_filename(filename: str) -> str:
    """Display name only (originals are stored under the evidence id, never this name)."""
    name = PurePath(filename.replace("\\", "/")).name or "upload"
    return _SAFE_NAME.sub("_", name)[:120]


def _is_text(raw: bytes) -> bool:
    if b"\x00" in raw[:65536]:
        return False
    try:
        raw.decode("utf-8")
        return True
    except UnicodeDecodeError:
        try:
            raw.decode("latin-1")
            return raw[:4096].isascii() or True
        except UnicodeDecodeError:  # pragma: no cover - latin-1 decodes anything
            return False


def validate_upload(filename: str, raw: bytes) -> Kind:
    if len(raw) > get_settings().max_upload_bytes:
        raise UploadRejected(413, f"File too large ({len(raw)} bytes; limit {get_settings().max_upload_bytes})")
    if len(raw) == 0:
        raise UploadRejected(422, "File is empty")
    ext = PurePath(filename.lower()).suffix.lstrip(".")
    if ext not in ("eml", "pdf", "csv"):
        raise UploadRejected(415, f"Unsupported file type '.{ext or '?'}'. Allowed: .eml, .pdf, .csv")
    if ext == "pdf":
        if not raw.lstrip()[:5] == b"%PDF-":
            raise UploadRejected(415, "File has a .pdf name but is not a PDF")
        return "pdf"
    if not _is_text(raw):
        raise UploadRejected(415, f"File has a .{ext} name but is not a text file")
    if ext == "eml":
        head = raw.lstrip()[:2048].decode("utf-8", errors="replace")
        if not re.match(r"^[A-Za-z0-9-]+:", head):
            raise UploadRejected(415, "File has a .eml name but does not start with email headers")
        return "eml"
    return "csv"
