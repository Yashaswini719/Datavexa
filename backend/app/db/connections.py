"""Async database connection pools + lifespan (Task 3.1).

Two runtime pools, built from environment config:
  * ``introspect`` — SQLAlchemy async engine (asyncpg dialect) using
    ``app_introspect``. Used for catalog introspection only.
  * ``reader`` — raw asyncpg pool using ``app_reader``. Used by the
    read-only executor to run validated SQL.

No ``app_owner``/admin pool exists here. The lifespan helpers initialize and
tear the pools down; FastAPI wiring (main.py) is Task 6.
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from dataclasses import dataclass

import asyncpg
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.config import Settings
from app.core.logging import get_logger
from app.db.executor import ReadOnlyExecutor


@dataclass
class Pools:
    introspect: AsyncEngine
    reader: asyncpg.Pool
    executor: ReadOnlyExecutor
    semaphore: asyncio.Semaphore


def _introspect_url(settings: Settings) -> URL:
    return URL.create(
        "postgresql+asyncpg",
        username=settings.DB_INTROSPECT_USER,
        password=settings.DB_INTROSPECT_PASSWORD,
        host=settings.DB_HOST,
        port=settings.DB_PORT,
        database=settings.DB_NAME,
    )


async def init_pools(settings: Settings) -> Pools:
    log = get_logger("connections")
    engine = create_async_engine(
        _introspect_url(settings),
        pool_size=settings.DB_POOL_MAX_SIZE,
        max_overflow=0,
        pool_timeout=settings.DB_POOL_COMMAND_TIMEOUT_S,
        pool_pre_ping=True,
    )
    pool = await asyncpg.create_pool(
        host=settings.DB_HOST,
        port=settings.DB_PORT,
        database=settings.DB_NAME,
        user=settings.DB_READER_USER,
        password=settings.DB_READER_PASSWORD,
        min_size=settings.DB_POOL_MIN_SIZE,
        max_size=settings.DB_POOL_MAX_SIZE,
        command_timeout=settings.DB_POOL_COMMAND_TIMEOUT_S,
    )
    semaphore = asyncio.Semaphore(settings.MAX_CONCURRENT_QUERIES)
    executor = ReadOnlyExecutor(pool, settings=settings, semaphore=semaphore)
    log.info(
        "db_pools_initialized",
        extra={"fields": {"reader_max": settings.DB_POOL_MAX_SIZE, "concurrency": settings.MAX_CONCURRENT_QUERIES}},
    )
    return Pools(introspect=engine, reader=pool, executor=executor, semaphore=semaphore)


async def close_pools(pools: Pools) -> None:
    log = get_logger("connections")
    await pools.reader.close()
    await pools.introspect.dispose()
    log.info("db_pools_closed")


@asynccontextmanager
async def db_lifespan(settings: Settings):
    """Reusable lifespan: initialize pools, yield them, then close on exit."""
    pools = await init_pools(settings)
    try:
        yield pools
    finally:
        await close_pools(pools)
