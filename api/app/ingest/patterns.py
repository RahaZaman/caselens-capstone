"""Regexes shared by the email and PDF parsers to pull invoice facts out of text."""

from __future__ import annotations

import re

ACCOUNT = re.compile(
    r"(?:account(?:\s*(?:number|no\.?|#))?|acct\.?|a/c|iban)\s*(?:ending(?:\s+in)?|:|#)?\s*[:#]?\s*"
    r"(?P<num>(?:[*xX•]{2,}[\s-]?)?[\dX*xX][\d*xX \-]{1,30}\d{4}|\d{4})\b",
    re.I,
)
INVOICE_ID = re.compile(r"\b(INV-?\d{3,})\b", re.I)
AMOUNT = re.compile(
    r"(?:amount\s+due|total\s+due|balance\s+due|total|amount)\s*[:]?\s*(?P<cur>[A-Z]{3})?\s*\$?\s*(?P<amt>\d{1,3}(?:,\d{3})*(?:\.\d{2})|\d+\.\d{2})",
    re.I,
)
VENDOR_ID = re.compile(r"\bvendor\s*id\s*[:#]?\s*(V-\d+)\b", re.I)
DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


# IBANs are alphanumeric, so ACCOUNT does not match them. Upper case only, to avoid ordinary words.
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ -]?[A-Z0-9]{4}){2,7}(?:[ -]?[A-Z0-9]{1,3})?\b")


def is_iban(text: str) -> bool:
    return sum(ch.isdigit() for ch in text) >= 8


def account_last4s(text: str) -> list[str]:
    """Last 4 digits of every account number or IBAN in the text, in order, without repeats."""
    found = [(m.start(), last4(m.group("num"))) for m in ACCOUNT.finditer(text)]
    found += [(m.start(), last4(m.group(0))) for m in IBAN.finditer(text) if is_iban(m.group(0))]
    return list(dict.fromkeys(v for _, v in sorted(found, key=lambda x: x[0]) if v))


def last4(num: str) -> str | None:
    digits = re.sub(r"\D", "", num)
    return digits[-4:] if len(digits) >= 4 else None
