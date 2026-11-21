"""Response builders + JSON-safe serialization (Task 6.2).

NUMERIC (Decimal) values are serialized as JSON strings to preserve exact
precision (no float conversion); None stays JSON null; datetimes become ISO
strings. The X-Request-Id header is added by RequestIdMiddleware, not here.
"""
from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fastapi.responses import JSONResponse

from app.pipeline.orchestrator import PipelineResult


def _json_safe(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, Decimal):
        return str(v)  # preserve exact value, avoid float rounding
    if isinstance(v, (datetime, date)):
        return v.isoformat()
    return v


def serialize_rows(rows: list[tuple]) -> list[list[Any]]:
    return [[_json_safe(c) for c in row] for row in rows]


def success_response(pr: PipelineResult, request_id: str) -> JSONResponse:
    return JSONResponse(
        {
            "question": pr.question,
            "sql": pr.sql,
            "columns": list(pr.columns),
            "rows": serialize_rows(pr.rows),
            "row_count": pr.row_count,
            "truncated": pr.truncated,
            "answer": pr.answer,
            "status": "success",
            "request_id": request_id,
        }
    )


def clarification_response(pr: PipelineResult, request_id: str) -> JSONResponse:
    return JSONResponse(
        {
            "question": pr.question,
            "sql": None,
            "columns": [],
            "rows": [],
            "row_count": 0,
            "truncated": False,
            "answer": None,
            "status": "clarification",
            "clarification": pr.clarification,
            "request_id": request_id,
        }
    )


def error_response(code: str, message: str, request_id: str, status_code: int) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message, "request_id": request_id}},
        status_code=status_code,
    )
