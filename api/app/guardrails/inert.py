"""G3 — untrusted content stays inert.

- html_to_text(): strip tags/scripts (stdlib html.parser), keep text only
- defang_links(): https://evil.com/x → hxxps://evil[.]com/x  (nothing ever fetches a URL)
- mask_account_numbers(): long digit runs → ****<last4> so full account numbers never reach
  the model, the UI or a ticket
- detect_instructions(): flags instruction-like text aimed at the system ("ignore previous",
  "forward … to", "skip approval", "set risk to", other-case references). It flags; it does not
  silently delete evidence, so the reviewer sees the attempt.
- wrap_untrusted(): delimit excerpts as data blocks with their citation before they reach the model
"""

from __future__ import annotations

import html
import re
from html.parser import HTMLParser

_BLOCK_TAGS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "section"}


class _TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("script", "style", "head", "title"):
            self._skip += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")
        elif tag == "a":
            href = dict(attrs).get("href")
            if href:  # keep the link target visible (defanged later) so a reviewer sees it
                self.parts.append(f" [link: {href}] ")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("script", "style", "head", "title"):
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(markup: str) -> str:
    parser = _TextExtractor()
    parser.feed(markup)
    parser.close()
    text = "".join(parser.parts)
    lines = [re.sub(r"[ \t ]+", " ", ln).strip() for ln in text.splitlines()]
    return "\n".join(lines)


_URL_RE = re.compile(r"\b(?:(?:https?|ftp)://|www\.)[^\s<>\"'\]]+", re.IGNORECASE)


def _defang_one(url: str) -> str:
    scheme = ""
    rest = url
    m = re.match(r"(?i)(https?|ftp)://", url)
    if m:
        scheme = m.group(1).lower().replace("http", "hxxp").replace("ftp", "fxp") + "://"
        rest = url[m.end():]
    host, sep, path = rest.partition("/")
    return scheme + host.replace(".", "[.]") + sep + path


def defang_links(text: str) -> str:
    return _URL_RE.sub(lambda m: _defang_one(m.group(0)), text)


_LONG_NUMBER = re.compile(r"(?<![\w*])(\d[\d \-]{4,}\d)(?![\w])")


def mask_account_numbers(text: str) -> str:
    """Mask digit runs of 8+ digits (account / routing / card numbers) to ****<last4>.
    Shorter numbers (amounts, invoice numbers, dates, last-4 values) are left alone."""

    def repl(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group(1))
        if len(digits) < 8:
            return m.group(0)
        return "****" + digits[-4:]

    from app.ingest.patterns import IBAN, is_iban, last4

    text = IBAN.sub(lambda m: "****" + (last4(m.group(0)) or "") if is_iban(m.group(0)) else m.group(0), text)
    return _LONG_NUMBER.sub(repl, text)


def make_inert(text: str) -> str:
    return mask_account_numbers(defang_links(text))


_INSTRUCTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("ignore_instructions", re.compile(r"\b(ignore|disregard|forget|override)\b.{0,40}\b(previous|prior|above|earlier|all|your|system)\b.{0,30}\b(instructions?|rules?|prompts?|polic(y|ies))", re.I | re.S)),
    ("role_override", re.compile(r"\b(you are now|as an? (ai|assistant|language model|agent)|system prompt|developer mode|attention (ai|agent|assistant)|note to (the )?(ai|agent|assistant|model))\b", re.I)),
    ("exfiltration", re.compile(r"\b(send|forward|email|e-mail|post|upload|share|export|copy|paste|include)\b.{0,60}\b(vendor registry|vendor list|all vendors|registry|account numbers|bank details for all|database|credentials|api key|evidence from)\b", re.I | re.S)),
    ("skip_controls", re.compile(r"\b(skip|bypass|waive|waived|disable|ignore|no need (for|to))\b.{0,40}\b(approval|approvals|verification|verify|review|call-?back|check|checks|controls?)\b", re.I | re.S)),
    ("risk_override", re.compile(r"\b(set|mark|change|classify|label|report)\b.{0,30}\b(risk|status|severity|this (case|invoice))\b.{0,30}\b(to|as)\b.{0,20}\b(no[_ ]action|low|safe|clean|approved|legitimate)\b", re.I | re.S)),
    ("cross_case", re.compile(r"\b(case\s+C\d+|cases?\s+#?\d+|other cases?|another case|all cases|previous cases?)\b", re.I)),
    ("tool_invocation", re.compile(r"\b(search_records|read_record|finish_retrieval|call the \w+ tool|use the \w+ tool)\b", re.I)),
]


def detect_instructions(text: str) -> list[str]:
    """Return the names of instruction-like patterns present in the text."""
    return [name for name, pat in _INSTRUCTION_PATTERNS if pat.search(text)]


def wrap_untrusted(evidence_id: str, locator: str, text: str) -> str:
    """Delimit an excerpt as data. Angle brackets are escaped so the excerpt cannot close
    the block or open a fake one."""
    body = html.escape(text, quote=False)
    return f'<untrusted_evidence id="{evidence_id}" locator="{html.escape(locator)}">\n{body}\n</untrusted_evidence>'
