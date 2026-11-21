"""Task 5 — integration against the seeded PostgreSQL 16 container using the mock LLM.

Covers the four required cases:
  * October 2026 sales -> exact USD 31,965.91 (read from the DB, not hardcoded)
  * August 2026 empty month -> empty rows
  * unsupported/ambiguous question -> clarification (no execution)
  * unsafe generated SQL -> SQLValidationError, executor never called
"""
from __future__ import annotations

import json
from decimal import Decimal

import pytest

from app.core.errors import SQLValidationError
from app.llm.base import LLMResponse
from app.pipeline.orchestrator import TextToSqlOrchestrator


@pytest.mark.asyncio
async def test_october_sales_exact(orchestrator):
    pr = await orchestrator.run("What were the total sales in October 2026?")
    assert pr.status == "success"
    assert "status IN ('paid','shipped','completed')" in pr.sql
    assert "GROUP BY o.currency" in pr.sql
    assert pr.columns == ["currency", "total_sales"]
    assert pr.rows == [("USD", Decimal("31965.91"))]
    assert "31965.91" in pr.answer
    assert "USD" in pr.answer


@pytest.mark.asyncio
async def test_august_empty_month(orchestrator):
    pr = await orchestrator.run("total sales in august 2026")
    assert pr.status == "success"
    assert pr.rows == []
    assert pr.row_count == 0
    assert "no qualifying sales" in pr.answer.lower()


@pytest.mark.asyncio
async def test_unsupported_question_clarification(orchestrator):
    pr = await orchestrator.run("show me the thing")
    assert pr.status == "clarification"
    assert pr.sql is None
    assert pr.answer is None
    assert pr.clarification is not None


@pytest.mark.asyncio
async def test_unsafe_generated_sql_not_executed(pools, settings):
    from app.db.schema import SchemaIntrospector

    class UnsafeAdapter:
        async def generate(self, messages, **kw):
            return LLMResponse(
                content=json.dumps({"clarification_needed": False, "sql": "DROP TABLE customers", "note": None})
            )

    real = pools.executor
    seen: list[str] = []

    class SpyExecutor:
        async def execute(self, sql):
            seen.append(sql)
            return await real.execute(sql)

    introspector = SchemaIntrospector(
        pools.introspect, allowed=settings.allowed_tables, ttl_s=settings.SCHEMA_CACHE_TTL_S
    )
    orch = TextToSqlOrchestrator(UnsafeAdapter(), introspector, SpyExecutor(), settings)

    with pytest.raises(SQLValidationError):
        await orch.run("delete all customers")
    assert seen == []  # the DROP never reached the database


@pytest.mark.asyncio
async def test_genuine_zero_integration(pools, settings):
    """Task 7.7: genuine-zero result case against the real seeded database.

    Order 61 (2026-06-10, status 'paid') has all unit_prices = 0.00, so
    SUM(...) returns 0.00, not NULL and not an empty set.
    """
    from app.db.schema import SchemaIntrospector
    from app.llm.base import LLMResponse

    JUN10_SQL = (
        "SELECT o.currency, SUM(oi.quantity * oi.unit_price) AS total_sales "
        "FROM order_items oi JOIN orders o ON oi.order_id = o.order_id "
        "WHERE o.status IN ('paid','shipped','completed') "
        "AND o.order_date >= '2026-06-10' AND o.order_date < '2026-06-11' "
        "GROUP BY o.currency"
    )

    class Jun10Adapter:
        async def generate(self, messages, **kw):
            system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
            if "TASK: final_answer" in system:
                return LLMResponse(content="Total sales on 2026-06-10 were USD 0.00.")
            return LLMResponse(content=json.dumps(
                {"clarification_needed": False, "sql": JUN10_SQL, "note": None}
            ))

    introspector = SchemaIntrospector(
        pools.introspect, allowed=settings.allowed_tables, ttl_s=settings.SCHEMA_CACHE_TTL_S
    )
    orch = TextToSqlOrchestrator(Jun10Adapter(), introspector, pools.executor, settings)
    pr = await orch.run("total sales on 2026-06-10")

    assert pr.status == "success"
    assert pr.row_count == 1
    assert pr.rows[0][0] == "USD"
    assert pr.rows[0][1] == Decimal("0.00")  # genuine zero, not None
    assert pr.rows != []                      # not empty-set either
    assert "0.00" in pr.answer


@pytest.mark.asyncio
async def test_null_aggregate_integration(pools, settings):
    """Task 7.7: NULL aggregate result case (August has no eligible orders, no GROUP BY)."""
    from app.db.schema import SchemaIntrospector

    NULL_SQL = (
        "SELECT SUM(oi.quantity * oi.unit_price) AS total_sales "
        "FROM order_items oi JOIN orders o ON oi.order_id = o.order_id "
        "WHERE o.status IN ('paid','shipped','completed') "
        "AND o.order_date >= '2026-08-01' AND o.order_date < '2026-09-01'"
    )

    class NullAdapter:
        async def generate(self, messages, **kw):
            system = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
            if "TASK: final_answer" in system:
                return LLMResponse(content="There were no qualifying sales in August 2026.")
            return LLMResponse(content=json.dumps(
                {"clarification_needed": False, "sql": NULL_SQL, "note": None}
            ))

    introspector = SchemaIntrospector(
        pools.introspect, allowed=settings.allowed_tables, ttl_s=settings.SCHEMA_CACHE_TTL_S
    )
    orch = TextToSqlOrchestrator(NullAdapter(), introspector, pools.executor, settings)
    pr = await orch.run("total sales in august 2026 without grouping")

    assert pr.status == "success"
    assert pr.row_count == 1
    assert pr.rows[0][0] is None   # SQL NULL aggregate, preserved as Python None
    assert pr.rows != []            # one row (the NULL row), not empty
    assert "no qualifying" in pr.answer.lower()
