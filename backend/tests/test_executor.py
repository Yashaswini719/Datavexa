"""Task 3.3 — read-only executor: exactness, limits, semantics, security."""
from __future__ import annotations

import asyncio
import time
from decimal import Decimal

import pytest

from app.config import Settings
from app.core.errors import QueryTimedOutError, SQLError
from app.db.executor import ReadOnlyExecutor

OCT_SQL = """
SELECT o.currency, SUM(oi.quantity * oi.unit_price) AS total_sales
FROM order_items oi JOIN orders o ON oi.order_id = o.order_id
WHERE o.status IN ('paid','shipped','completed')
  AND o.order_date >= '2026-10-01' AND o.order_date < '2026-11-01'
GROUP BY o.currency
"""
AUG_GRP = """
SELECT o.currency, SUM(oi.quantity * oi.unit_price)
FROM order_items oi JOIN orders o ON oi.order_id = o.order_id
WHERE o.status IN ('paid','shipped','completed')
  AND o.order_date >= '2026-08-01' AND o.order_date < '2026-09-01'
GROUP BY o.currency
"""
AUG_NULL = """
SELECT SUM(oi.quantity * oi.unit_price)
FROM order_items oi JOIN orders o ON oi.order_id = o.order_id
WHERE o.status IN ('paid','shipped','completed')
  AND o.order_date >= '2026-08-01' AND o.order_date < '2026-09-01'
"""
JUN10 = """
SELECT o.currency, SUM(oi.quantity * oi.unit_price)
FROM order_items oi JOIN orders o ON oi.order_id = o.order_id
WHERE o.status IN ('paid','shipped','completed')
  AND o.order_date >= '2026-06-10' AND o.order_date < '2026-06-11'
GROUP BY o.currency
"""


@pytest.mark.asyncio
async def test_october_revenue_is_exact_decimal(pools):
    res = await pools.executor.execute(OCT_SQL)
    assert res.result_case == "rows"
    assert res.row_count == 1
    assert res.columns == ["currency", "total_sales"]
    assert res.rows[0][0] == "USD"
    value = res.rows[0][1]
    assert isinstance(value, Decimal)        # exact NUMERIC, no float conversion
    assert value == Decimal("31965.91")      # matches the verified seed total


@pytest.mark.asyncio
async def test_empty_result_set(pools):
    res = await pools.executor.execute(AUG_GRP)
    assert res.rows == []
    assert res.row_count == 0
    assert res.result_case == "empty"
    # column metadata is still available for an empty result
    assert res.columns == ["currency", "sum"]


@pytest.mark.asyncio
async def test_null_aggregate_distinct_from_zero(pools):
    res = await pools.executor.execute(AUG_NULL)
    assert res.row_count == 1
    assert res.rows[0][0] is None
    assert res.result_case == "null_aggregate"


@pytest.mark.asyncio
async def test_genuine_numeric_zero(pools):
    res = await pools.executor.execute(JUN10)
    assert res.row_count == 1
    assert res.rows[0][0] == "USD"
    assert res.rows[0][1] == Decimal("0.00")
    assert res.result_case == "rows"          # zero is "rows", not NULL/empty


@pytest.mark.asyncio
async def test_row_limit_truncates_results(settings: Settings, pools):
    s = settings.model_copy(update={"QUERY_ROW_LIMIT": 10})
    ex = ReadOnlyExecutor(pools.reader, settings=s, semaphore=pools.semaphore)
    res = await ex.execute("SELECT * FROM order_items")
    assert res.row_count == 10
    assert res.truncated is True
    assert len(res.rows) == 10


@pytest.mark.asyncio
async def test_statement_timeout_raises_generic_error(settings: Settings, pools):
    s = settings.model_copy(update={"QUERY_STATEMENT_TIMEOUT_MS": 300})
    ex = ReadOnlyExecutor(pools.reader, settings=s, semaphore=pools.semaphore)
    with pytest.raises(QueryTimedOutError):
        await ex.execute("SELECT pg_sleep(2)")
    # A timed-out query must not poison the connection; the next call works.
    res = await ex.execute("SELECT 1 AS one")
    assert res.rows == [(1,)]


@pytest.mark.asyncio
async def test_read_only_transaction_blocks_writes(pools):
    before = await pools.reader.fetchval("SELECT count(*) FROM customers")
    with pytest.raises(SQLError):
        await pools.executor.execute(
            "INSERT INTO customers (customer_id, first_name, last_name, email) "
            "VALUES (9999, 'A', 'B', 'x9@y.com')"
        )
    after = await pools.reader.fetchval("SELECT count(*) FROM customers")
    assert after == before                       # no mutation occurred


@pytest.mark.asyncio
async def test_concurrency_semaphore_serializes(settings: Settings, pools):
    s = settings.model_copy(update={"MAX_CONCURRENT_QUERIES": 1})
    ex = ReadOnlyExecutor(pools.reader, settings=s, semaphore=asyncio.Semaphore(1))

    async def slow():
        await ex.execute("SELECT pg_sleep(0.3)")

    t0 = time.monotonic()
    await asyncio.gather(slow(), slow())
    elapsed = time.monotonic() - t0
    # Capacity 1 serializes two 0.3s sleeps -> ~0.6s, not ~0.3s.
    assert elapsed >= 0.55
