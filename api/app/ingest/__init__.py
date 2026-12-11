"""Evidence parsers. Each returns fields with locators plus locator-addressed text chunks.

Parsers never execute or fetch anything; links are kept as defanged text (guardrails.inert).
"""

from dataclasses import dataclass, field
from typing import Any


@dataclass
class ParsedField:
    name: str
    value: str
    locator: str


@dataclass
class ParsedChunk:
    locator: str
    text: str


@dataclass
class ParsedEvidence:
    kind: str  # eml | pdf | csv | reference
    fields: list[ParsedField] = field(default_factory=list)
    chunks: list[ParsedChunk] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)
    records: list[dict[str, Any]] = field(default_factory=list)  # csv rows (with "row" locator number)

    def add_field(self, name: str, value: str | None, locator: str) -> None:
        if value is None:
            return
        value = str(value).strip()
        if value and not any(f.name == name for f in self.fields):
            self.fields.append(ParsedField(name, value, locator))

    def to_parsed_json(self) -> dict[str, Any]:
        return {
            "fields": [f.__dict__ for f in self.fields],
            "records": self.records,
        }
