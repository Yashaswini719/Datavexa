"""Structured JSON logging + request-id context (see design.md §9).

Logs are server-side only. This module never logs secrets; callers must not
pass credentials into log fields. The structured ``fields`` extra dict is
merged into the JSON record.
"""
from __future__ import annotations

import contextvars
import json
import logging
import sys
import uuid

_request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")
_configured = False


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": self.formatTime(record, "%Y-%m-%dT%H:%M:%S"),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": _request_id_var.get(),
        }
        fields = getattr(record, "fields", None)
        if isinstance(fields, dict):
            payload.update(fields)
        return json.dumps(payload, default=str)


def setup_logging(level: str | int = "INFO") -> None:
    global _configured
    log = logging.getLogger("text_to_sql")
    if _configured:
        return
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    log.addHandler(handler)
    log.setLevel(level)
    log.propagate = False
    _configured = True


def get_logger(name: str = "text_to_sql") -> logging.Logger:
    setup_logging()
    return logging.getLogger(name)


def new_request_id() -> str:
    rid = uuid.uuid4().hex[:12]
    _request_id_var.set(rid)
    return rid


def set_request_id(rid: str) -> None:
    _request_id_var.set(rid)
