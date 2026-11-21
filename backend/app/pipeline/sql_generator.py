"""SQL generator (Task 5.3).

Builds the SQL-generation prompt from a SchemaContext, calls the configured LLM
adapter, and parses the structured JSON response into a ``SqlGenerationResult``.
Malformed or incomplete provider output raises ``LLMParseError``. This stage
NEVER executes SQL and never touches the database.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date

from app.core.errors import LLMParseError
from app.db.schema import SchemaContext
from app.llm.base import LLMAdapter
from app.prompts.sql_generation import build_sql_generation_messages


@dataclass(frozen=True)
class SqlGenerationResult:
    clarification_needed: bool
    sql: str | None
    note: str | None


class SqlGenerator:
    def __init__(self, adapter: LLMAdapter) -> None:
        self._adapter = adapter

    async def generate(
        self,
        question: str,
        schema: SchemaContext,
        *,
        today: date | None = None,
    ) -> SqlGenerationResult:
        messages = build_sql_generation_messages(question, schema, today)
        resp = await self._adapter.generate(messages)
        return _parse(resp.content or "")


def _parse(content: str) -> SqlGenerationResult:
    obj = _extract_json(content)
    if not isinstance(obj, dict):
        raise LLMParseError("The AI service did not return a valid SQL response.")

    if "clarification_needed" not in obj:
        raise LLMParseError("Missing 'clarification_needed' field in the AI response.")

    clarification_needed = bool(obj.get("clarification_needed"))
    note = obj.get("note")
    sql = obj.get("sql")

    if clarification_needed:
        return SqlGenerationResult(clarification_needed=True, sql=None, note=note)

    if not isinstance(sql, str) or not sql.strip():
        raise LLMParseError("Missing or empty 'sql' field in the AI response.")
    return SqlGenerationResult(clarification_needed=False, sql=sql.strip(), note=note)


def _extract_json(content: str) -> dict | None:
    s = content.strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\n?", "", s)
        s = re.sub(r"\n?```\s*$", "", s)
    start = s.find("{")
    end = s.rfind("}")
    if start == -1 or end == -1 or end < start:
        return None
    try:
        return json.loads(s[start : end + 1])
    except json.JSONDecodeError:
        return None
