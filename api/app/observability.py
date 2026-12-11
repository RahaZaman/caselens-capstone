"""Logging setup.

LOG_FORMAT=text (default, docker compose) → human-readable lines.
LOG_FORMAT=json (Cloud Run)               → one JSON object per line on stdout. Cloud Logging
parses these automatically: `severity` sets the log level and the other keys become
`jsonPayload.*`, which the log-based metrics in deploy/cloudrun/monitoring.ps1 filter on
(e.g. jsonPayload.event_type="guardrail").
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone

from app.config import get_settings

_SEVERITY = {"DEBUG": "DEBUG", "INFO": "INFO", "WARNING": "WARNING", "ERROR": "ERROR", "CRITICAL": "CRITICAL"}


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        entry = {
            "severity": _SEVERITY.get(record.levelname, "DEFAULT"),
            "message": record.getMessage(),
            "logger": record.name,
            "time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
        }
        extra = getattr(record, "fields", None)
        if isinstance(extra, dict):
            entry.update(extra)
        if record.exc_info:
            entry["stack_trace"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    if get_settings().log_format == "json":
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.handlers[:] = [handler]
    root.setLevel(logging.INFO)


event_log = logging.getLogger("caselens.events")


def log_event(**fields: object) -> None:
    """One structured line per run event (plan, plan_revision, guardrail, llm_call, review, …)."""
    event_log.info(str(fields.get("summary", "")), extra={"fields": fields})
