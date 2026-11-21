"""Mock LLM adapter (Task 4.2).

No network, no API key, fully deterministic. Supports the documented fixture
questions for SQL generation and a clarification for everything else — it
NEVER fabricates SQL for arbitrary questions.

For final answers it parses the actual result rows supplied in the prompt and
builds an answer grounded in those values. It does NOT hardcode any revenue
total: the October number is read from the rows it is given, so changing the
rows changes the answer.

Final-answer prompt format (produced by Task 5's answer prompt builder):

    QUESTION: <question>
    RESULT_CASE: empty | null_aggregate | rows
    COLUMNS: ["currency", "total_sales"]
    ROWS: [["USD", "31965.91"]]
    SQL: <sql, may span multiple lines>
"""
from __future__ import annotations

import json
import re

from app.llm.base import LLMAdapter, LLMResponse, extract_system, last_user_content

# Documented SQL-generation fixtures (design.md §9.2). The mock returns these as
# JSON the SQL generator parses. None of these embed a revenue total.
OCT_SALES_SQL = (
    "SELECT o.currency, SUM(oi.quantity * oi.unit_price) AS total_sales "
    "FROM order_items oi JOIN orders o ON oi.order_id = o.order_id "
    "WHERE o.status IN ('paid','shipped','completed') "
    "AND o.order_date >= '2026-10-01' AND o.order_date < '2026-11-01' "
    "GROUP BY o.currency"
)
AUG_SALES_SQL = (
    "SELECT o.currency, SUM(oi.quantity * oi.unit_price) AS total_sales "
    "FROM order_items oi JOIN orders o ON oi.order_id = o.order_id "
    "WHERE o.status IN ('paid','shipped','completed') "
    "AND o.order_date >= '2026-08-01' AND o.order_date < '2026-09-01' "
    "GROUP BY o.currency"  # August 2026 has no eligible orders -> empty result
)
OCT_COUNT_SQL = (
    "SELECT count(*) AS order_count FROM orders "
    "WHERE order_date >= '2026-10-01' AND order_date < '2026-11-01'"
)

_CLARIFICATION_NOTE = "The mock provider only supports documented fixture questions."


class MockLLMAdapter:
    """Deterministic, offline adapter used by tests and local dev."""

    async def generate(
        self,
        messages,
        *,
        temperature: float = 0.0,
        max_tokens: int | None = None,
        timeout: float | None = None,
    ) -> LLMResponse:
        system = extract_system(messages) or ""
        task = _detect_task(system)
        user = last_user_content(messages) or ""
        if task == "final_answer":
            content = _final_answer(user)
        else:
            content = _sql_generation(user)
        return LLMResponse(content=content, finish_reason="stop", usage={"prompt_tokens": 0, "completion_tokens": 0})


def _detect_task(system: str) -> str:
    m = re.search(r"TASK:\s*([A-Za-z_]+)", system)
    return m.group(1).lower() if m else "sql_generation"


def _sql_generation(user: str) -> str:
    q = re.sub(r"\s+", " ", user.strip().lower())
    if "total sales in october 2026" in q:
        return _sql_json(False, OCT_SALES_SQL, None)
    if "total sales in august 2026" in q:
        return _sql_json(False, AUG_SALES_SQL, None)
    if "how many orders in october 2026" in q:
        return _sql_json(False, OCT_COUNT_SQL, None)
    # Any other question: never fabricate SQL.
    return _sql_json(True, None, _CLARIFICATION_NOTE)


def _sql_json(clarification: bool, sql: str | None, note: str | None) -> str:
    return json.dumps({"clarification_needed": clarification, "sql": sql, "note": note})


def _final_answer(user: str) -> str:
    fields = _parse_fields(user)
    question = fields.get("QUESTION", "")
    result_case = (fields.get("RESULT_CASE") or "").lower()
    columns = _parse_json(fields.get("COLUMNS")) or []
    rows = _parse_json(fields.get("ROWS")) or []
    period = _extract_period(question)

    if result_case == "empty":
        if "sales" in question.lower():
            return f"No qualifying sales were found in {period}."
        return f"No qualifying results were found for {period}."
    if result_case == "null_aggregate":
        return f"There were no qualifying sales in {period}."

    if not rows:
        return f"No qualifying results were found for {period}."

    # Single currency + total row (the canonical sales shape).
    if len(rows) == 1 and len(rows[0]) == 2 and _is_currency_total(columns):
        currency, value = rows[0][0], rows[0][1]
        return f"Total sales in {period} were {currency} {value}."
    # Single count column.
    if len(rows) == 1 and len(rows[0]) == 1 and _is_count(columns):
        return f"There were {rows[0][0]} orders in {period}."

    # Generic tabulation grounded in the actual rows.
    parts = []
    for row in rows:
        parts.append(", ".join(f"{c}={v}" for c, v in zip(columns, row)))
    answer = "Result: " + " | ".join(parts)
    if (fields.get("TRUNCATED", "") or "").lower() in ("true", "1", "yes"):
        answer += " (showing a sample; results were truncated)"
    return answer


def _parse_fields(user: str) -> dict[str, str]:
    out: dict[str, str] = {}
    collecting_sql = False
    sql_buf: list[str] = []
    for line in user.splitlines():
        if collecting_sql:
            sql_buf.append(line)
            continue
        if line.startswith("SQL:"):
            collecting_sql = True
            sql_buf.append(line[len("SQL:"):].lstrip())
        elif line.startswith("QUESTION:"):
            out["QUESTION"] = line[len("QUESTION:"):].strip()
        elif line.startswith("RESULT_CASE:"):
            out["RESULT_CASE"] = line[len("RESULT_CASE:"):].strip()
        elif line.startswith("TRUNCATED:"):
            out["TRUNCATED"] = line[len("TRUNCATED:"):].strip()
        elif line.startswith("ROW_COUNT:"):
            out["ROW_COUNT"] = line[len("ROW_COUNT:"):].strip()
        elif line.startswith("COLUMNS:"):
            out["COLUMNS"] = line[len("COLUMNS:"):].strip()
        elif line.startswith("ROWS:"):
            out["ROWS"] = line[len("ROWS:"):].strip()
    if collecting_sql:
        out["SQL"] = "\n".join(sql_buf).strip()
    return out


def _parse_json(raw: str | None):
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def _is_currency_total(columns: list[str]) -> bool:
    if len(columns) != 2:
        return False
    first = (columns[0] or "").lower()
    second = (columns[1] or "").lower()
    return first == "currency" and ("total_sales" in second or "sales" in second or "sum" in second)


def _is_count(columns: list[str]) -> bool:
    if not columns:
        return False
    name = (columns[0] or "").lower()
    return "count" in name or "order_count" in name


def _extract_period(question: str) -> str:
    m = re.search(r"\b(?:in|for|of)\s+([A-Za-z]+ \d{4})\b", question, re.IGNORECASE)
    if m:
        month, year = m.group(1).split()
        return f"{month.capitalize()} {year}"
    m = re.search(r"\bon\s+(\d{4}-\d{2}-\d{2})\b", question, re.IGNORECASE)
    if m:
        return "on " + m.group(1)
    return "the selected period"


# Satisfy static type checkers that this matches the LLMAdapter protocol.
_: LLMAdapter = MockLLMAdapter()  # type: ignore[assignment]
