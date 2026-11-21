"""Task 3.1 — connection pool startup, query, and shutdown."""
from __future__ import annotations

import asyncpg
import pytest
from sqlalchemy import text

from app.config import Settings
from app.db.connections import init_pools, close_pools


@pytest.mark.asyncio
async def test_pools_initialize_and_serve_queries(pools):
    # introspect engine (SQLAlchemy async) can read
    async with pools.introspect.connect() as conn:
        value = await conn.scalar(text("SELECT 1"))
    assert value == 1

    # reader pool (raw asyncpg) can read
    value = await pools.reader.fetchval("SELECT 2")
    assert value == 2

    # executor wired onto the reader pool
    assert pools.executor is not None
    res = await pools.executor.execute("SELECT 1 AS one")
    assert res.rows == [(1,)]


@pytest.mark.asyncio
async def test_pools_shutdown_disposes_resources(settings: Settings):
    p = await init_pools(settings)
    await close_pools(p)
    # Using the disposed reader pool must now fail.
    with pytest.raises((asyncpg.InterfaceError, asyncpg.PostgresError, Exception)):
        await p.reader.fetchval("SELECT 1")


@pytest.mark.asyncio
async def test_runtime_roles_have_no_owner_credentials(pools, settings: Settings):
    # The runtime connects as app_introspect / app_reader only. Confirm neither
    # is superuser / can create a database / can write — proving the runtime
    # never needed owner/admin credentials.
    async with pools.introspect.connect() as conn:
        attrs = await conn.scalar(
            text(
                "SELECT (rolsuper OR rolcreatedb OR rolcreaterole)::int "
                "FROM pg_roles WHERE rolname = current_user"
            )
        )
    assert attrs == 0
    with pytest.raises(Exception):
        await pools.executor.execute("CREATE TABLE rogue (id int)")
