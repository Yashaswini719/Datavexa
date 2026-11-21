"""Schema introspection (Task 3.2).

Builds a structured ``SchemaContext`` from the PostgreSQL catalog using the
``app_introspect`` engine. Introspection is restricted to the approved
application tables, cached in-memory with a TTL, and enriched with the
documented sales metric and currency/date conventions so the SQL-generation
prompt (Task 5) can inject them without redefining business semantics.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone

from sqlalchemy import inspect as sa_inspect
from sqlalchemy.ext.asyncio import AsyncEngine

# Approved application tables; anything else in the schema is excluded.
DEFAULT_ALLOWED_TABLES = {"customers", "products", "orders", "order_items"}

# Documented business metric (requirements.md §6.1).
SALES_METRIC = {
    "sales": {
        "definition": "SUM(order_items.quantity * order_items.unit_price)",
        "eligible_statuses": ["paid", "shipped", "completed"],
        "group_by": "orders.currency",
        "currency_source": "orders.currency",
    }
}

# Documented date convention (requirements.md §6.2).
DATE_CONVENTION = {
    "date_filter": "half-open interval: inclusive start, exclusive end",
    "example": "October 2026 => order_date >= '2026-10-01' AND order_date < '2026-11-01'",
}


@dataclass(frozen=True)
class ColumnInfo:
    name: str
    data_type: str
    nullable: bool
    is_primary_key: bool = False


@dataclass(frozen=True)
class ForeignKey:
    column: str
    ref_table: str
    ref_column: str


@dataclass(frozen=True)
class TableInfo:
    name: str
    columns: list[ColumnInfo] = field(default_factory=list)
    primary_key: list[str] = field(default_factory=list)
    foreign_keys: list[ForeignKey] = field(default_factory=list)


@dataclass(frozen=True)
class SchemaContext:
    schema_name: str
    tables: list[TableInfo]
    metrics: dict
    conventions: dict
    generated_at: datetime


class SchemaIntrospector:
    def __init__(self, engine: AsyncEngine, *, allowed: set[str], ttl_s: int) -> None:
        self._engine = engine
        self._allowed = allowed or DEFAULT_ALLOWED_TABLES
        self._ttl = ttl_s
        self._cache: SchemaContext | None = None
        self._cached_at: float = 0.0
        self._lock = asyncio.Lock()

    async def get(self) -> SchemaContext:
        if self._cache is not None and (time.monotonic() - self._cached_at) < self._ttl:
            return self._cache
        async with self._lock:
            # Re-check under the lock to avoid a thundering herd.
            if self._cache is not None and (time.monotonic() - self._cached_at) < self._ttl:
                return self._cache
            self._cache = await self._build()
            self._cached_at = time.monotonic()
            return self._cache

    async def invalidate(self) -> None:
        async with self._lock:
            self._cache = None
            self._cached_at = 0.0

    async def _build(self) -> SchemaContext:
        allowed = self._allowed

        def _load(sync_conn) -> list[TableInfo]:
            insp = sa_inspect(sync_conn)
            tables: list[TableInfo] = []
            for tname in insp.get_table_names():
                if tname not in allowed:
                    continue
                pk = insp.get_pk_constraint(tname).get("constrained_columns") or []
                cols = [
                    ColumnInfo(
                        name=c["name"],
                        data_type=str(c["type"]),
                        nullable=bool(c.get("nullable", True)),
                        is_primary_key=c["name"] in pk,
                    )
                    for c in insp.get_columns(tname)
                ]
                fks: list[ForeignKey] = []
                for fk in insp.get_foreign_keys(tname):
                    ref_tbl = fk.get("referred_table")
                    for col, rcol in zip(
                        fk.get("constrained_columns", []),
                        fk.get("referred_columns", []),
                    ):
                        fks.append(ForeignKey(column=col, ref_table=ref_tbl, ref_column=rcol))
                tables.append(
                    TableInfo(
                        name=tname,
                        columns=cols,
                        primary_key=list(pk),
                        foreign_keys=fks,
                    )
                )
            # Deterministic order.
            tables.sort(key=lambda t: t.name)
            return tables

        async with self._engine.connect() as conn:
            tables = await conn.run_sync(_load)

        return SchemaContext(
            schema_name="public",
            tables=tables,
            metrics=SALES_METRIC,
            conventions=DATE_CONVENTION,
            generated_at=datetime.now(timezone.utc),
        )
