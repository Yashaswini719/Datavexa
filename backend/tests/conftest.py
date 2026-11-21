"""Shared fixtures for Task 3 tests.

Tests run against the seeded PostgreSQL 16 verification container. The
environment (DB_HOST/PORT/NAME + introspect/reader passwords) is supplied at
invocation time; Settings() reads it at run time.
"""
from __future__ import annotations

import pytest
import pytest_asyncio

from app.config import Settings
from app.db.connections import init_pools, close_pools
from app.db.schema import SchemaIntrospector


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings()


@pytest_asyncio.fixture
async def pools(settings: Settings):
    p = await init_pools(settings)
    yield p
    await close_pools(p)


@pytest_asyncio.fixture
async def introspector(pools, settings: Settings) -> SchemaIntrospector:
    return SchemaIntrospector(
        pools.introspect, allowed=settings.allowed_tables, ttl_s=settings.SCHEMA_CACHE_TTL_S
    )


# ---------------------------------------------------------------------------
# Task 5 fixtures
# ---------------------------------------------------------------------------
from datetime import datetime, timezone  # noqa: E402

from app.db.schema import (  # noqa: E402
    ColumnInfo, DATE_CONVENTION, ForeignKey, SALES_METRIC, SchemaContext, TableInfo,
)


@pytest.fixture(scope="session")
def schema_context() -> SchemaContext:
    """A faithful, hardcoded SchemaContext for no-DB unit tests."""
    tables = [
        TableInfo(
            "customers",
            [
                ColumnInfo("customer_id", "BIGINT", False, True),
                ColumnInfo("first_name", "TEXT", False),
                ColumnInfo("last_name", "TEXT", False),
                ColumnInfo("email", "TEXT", False),
                ColumnInfo("created_at", "TIMESTAMP WITH TIME ZONE", False),
            ],
            ["customer_id"],
            [],
        ),
        TableInfo(
            "order_items",
            [
                ColumnInfo("order_item_id", "BIGINT", False, True),
                ColumnInfo("order_id", "BIGINT", False),
                ColumnInfo("product_id", "BIGINT", False),
                ColumnInfo("quantity", "INTEGER", False),
                ColumnInfo("unit_price", "NUMERIC(12,2)", False),
            ],
            ["order_item_id"],
            [
                ForeignKey(column="order_id", ref_table="orders", ref_column="order_id"),
                ForeignKey(column="product_id", ref_table="products", ref_column="product_id"),
            ],
        ),
        TableInfo(
            "orders",
            [
                ColumnInfo("order_id", "BIGINT", False, True),
                ColumnInfo("customer_id", "BIGINT", False),
                ColumnInfo("order_date", "TIMESTAMP WITH TIME ZONE", False),
                ColumnInfo("currency", "TEXT", False),
                ColumnInfo("status", "TEXT", False),
            ],
            ["order_id"],
            [ForeignKey(column="customer_id", ref_table="customers", ref_column="customer_id")],
        ),
        TableInfo(
            "products",
            [
                ColumnInfo("product_id", "BIGINT", False, True),
                ColumnInfo("name", "TEXT", False),
                ColumnInfo("category", "TEXT", False),
                ColumnInfo("price", "NUMERIC(12,2)", False),
                ColumnInfo("stock", "INTEGER", False),
            ],
            ["product_id"],
            [],
        ),
    ]
    tables.sort(key=lambda t: t.name)
    return SchemaContext(
        schema_name="public",
        tables=tables,
        metrics=SALES_METRIC,
        conventions=DATE_CONVENTION,
        generated_at=datetime.now(timezone.utc),
    )


@pytest_asyncio.fixture
async def orchestrator(pools, settings: Settings):
    """Orchestrator wired to the real DB pools + the mock LLM adapter (no key)."""
    from app.db.schema import SchemaIntrospector
    from app.llm.mock_adapter import MockLLMAdapter
    from app.pipeline.orchestrator import TextToSqlOrchestrator

    introspector = SchemaIntrospector(
        pools.introspect, allowed=settings.allowed_tables, ttl_s=settings.SCHEMA_CACHE_TTL_S
    )
    return TextToSqlOrchestrator(MockLLMAdapter(), introspector, pools.executor, settings)
