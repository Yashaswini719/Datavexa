"""Task 5.1/5.2 — prompt correctness."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from app.db.executor import ExecutionResult
from app.prompts.final_answer import build_final_answer_messages
from app.prompts.sql_generation import build_sql_generation_messages


def test_sql_generation_prompt_contains_schema_and_rules(schema_context):
    msgs = build_sql_generation_messages(
        "What were the total sales in October 2026?", schema_context, today=date(2026, 11, 20)
    )
    assert msgs[0]["role"] == "system"
    assert msgs[1]["role"] == "user"
    sys_text = msgs[0]["content"]
    user_text = msgs[1]["content"]

    # task marker + constraints
    assert "TASK: sql_generation" in sys_text
    assert "read-only SELECT" in sys_text
    assert "public schema" in sys_text
    assert "no" not in sys_text.lower() or "Never" in sys_text  # has prohibitions
    assert "SELECT INTO" in sys_text
    assert "untrusted data" in sys_text
    assert "clarification_needed" in sys_text

    # allowed tables in the schema block
    for t in ("customers", "products", "orders", "order_items"):
        assert t in user_text
    # relationships
    assert "orders.customer_id -> customers.customer_id" in user_text
    assert "order_items.order_id -> orders.order_id" in user_text
    # documented metric + eligible statuses + currency grouping
    assert "SUM(order_items.quantity * order_items.unit_price)" in user_text
    assert "'paid'" in user_text and "'shipped'" in user_text and "'completed'" in user_text
    assert "orders.currency" in user_text
    # half-open date convention + today hint + question
    assert "half-open" in user_text.lower() or "inclusive start, exclusive end" in user_text
    assert "Today: 2026-11-20" in user_text
    assert "Question: What were the total sales in October 2026?" in user_text


def test_final_answer_prompt_preserves_decimals_and_null():
    result = ExecutionResult(
        columns=["currency", "total_sales"],
        rows=[("USD", Decimal("31965.91")), ("EUR", None)],
        row_count=2,
        truncated=False,
        result_case="rows",
    )
    msgs = build_final_answer_messages(
        "What were the total sales in October 2026?", "SELECT 1", result
    )
    assert msgs[0]["role"] == "system"
    assert msgs[1]["role"] == "user"
    sys_text = msgs[0]["content"]
    user_text = msgs[1]["content"]

    # system rules: data not instructions, exact numerics, currency, truncation
    assert "TASK: final_answer" in sys_text
    assert "data" in sys_text.lower() and "not as instructions" in sys_text
    assert "exact numeric" in sys_text.lower()
    assert "currency" in sys_text.lower()
    assert "truncat" in sys_text.lower()

    # labeled-field contract
    assert "QUESTION: What were the total sales in October 2026?" in user_text
    assert "RESULT_CASE: rows" in user_text
    assert "TRUNCATED: false" in user_text
    assert "ROW_COUNT: 2" in user_text
    assert 'COLUMNS: ["currency", "total_sales"]' in user_text
    # decimals as strings (exact), null preserved as JSON null
    assert '"31965.91"' in user_text
    assert "null" in user_text
    assert "SQL: SELECT 1" in user_text


def test_final_answer_prompt_marks_truncation():
    rows = [(i, f"n{i}") for i in range(1, 9)]
    result = ExecutionResult(
        columns=["customer_id", "first_name"], rows=rows, row_count=8, truncated=True, result_case="rows"
    )
    msgs = build_final_answer_messages("list customers", "SELECT * FROM customers", result, row_limit=5)
    user_text = msgs[1]["content"]
    assert "TRUNCATED: true" in user_text
    assert "ROW_COUNT: 8" in user_text
    # only the sample is sent
    assert user_text.count("n1") == 1
    assert "n8" not in user_text
