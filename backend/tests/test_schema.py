"""Task 3.2 — schema introspection, restriction, and TTL cache."""
from __future__ import annotations

import pytest


@pytest.mark.asyncio
async def test_introspection_returns_only_approved_tables(introspector):
    ctx = await introspector.get()
    names = {t.name for t in ctx.tables}
    assert names == {"customers", "products", "orders", "order_items"}
    assert ctx.schema_name == "public"


@pytest.mark.asyncio
async def test_introspection_columns_primary_keys_and_foreign_keys(introspector):
    ctx = await introspector.get()
    orders = next(t for t in ctx.tables if t.name == "orders")
    col_names = {c.name for c in orders.columns}
    assert {"order_id", "customer_id", "order_date", "currency", "status"} <= col_names
    assert set(orders.primary_key) == {"order_id"}
    fk_cols = {fk.column for fk in orders.foreign_keys}
    assert "customer_id" in fk_cols

    # order_items carries the two FKs and the NUMERIC money column.
    items = next(t for t in ctx.tables if t.name == "order_items")
    assert {fk.ref_table for fk in items.foreign_keys} == {"orders", "products"}
    unit_price = next(c for c in items.columns if c.name == "unit_price")
    assert "NUMERIC" in unit_price.data_type.upper()
    quantity = next(c for c in items.columns if c.name == "quantity")
    assert quantity.is_primary_key is False


@pytest.mark.asyncio
async def test_schema_context_includes_metric_and_currency_semantics(introspector):
    ctx = await introspector.get()
    assert "sales" in ctx.metrics
    metric = ctx.metrics["sales"]
    assert metric["definition"] == "SUM(order_items.quantity * order_items.unit_price)"
    assert set(metric["eligible_statuses"]) == {"paid", "shipped", "completed"}
    assert metric["group_by"] == "orders.currency"
    assert metric["currency_source"] == "orders.currency"
    assert "half-open" in ctx.conventions["date_filter"].lower()


@pytest.mark.asyncio
async def test_schema_context_is_cached_within_ttl(introspector):
    a = await introspector.get()
    b = await introspector.get()
    assert a is b  # same cached object within TTL


@pytest.mark.asyncio
async def test_schema_context_rebuilds_after_invalidation(introspector):
    a = await introspector.get()
    await introspector.invalidate()
    b = await introspector.get()
    assert a is not b
    assert {t.name for t in b.tables} == {"customers", "products", "orders", "order_items"}
