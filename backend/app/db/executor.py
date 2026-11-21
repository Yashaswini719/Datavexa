"""Read-only SQL executor (Task 3.3).

Executes validated SQL ONLY as ``app_reader`` inside a ``READ ONLY``
transaction with a per-statement ``statement_timeout`` and a server-side
row cap. The validator (Task 5) runs before this; DB permissions remain the
final security boundary, so even bypassed validation cannot mutate data.

Properties enforced:
  * asyncpg returns ``decimal.Decimal`` for NUMERIC (exact, no float).
  * ``None`` is preserved distinct from ``0.00`` and from an empty result.
  * Concurrency is bounded by an ``asyncio.Semaphore`` (MAX_CONCURRENT_QUERIES).
  * DB errors are sanitized: the real SQLSTATE/SQL text is logged server-side
    only; callers receive generic domain exceptions.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass

import asyncpg

from app.config import Settings
from app.core.errors import DatabaseUnavailableError, QueryTimedOutError, SQLError
from app.core.logging import get_logger


@dataclass(frozen=True)
class ExecutionResult:
    columns: list[str]
    rows: list[tuple]
    row_count: int
    truncated: bool
    result_case: str  # "empty" | "null_aggregate" | "rows"


class ReadOnlyExecutor:
    def __init__(
        self,
        pool: asyncpg.Pool,
        *,
        settings: Settings,
        semaphore: asyncio.Semaphore | None = None,
    ) -> None:
        self._pool = pool
        self._timeout_ms = int(settings.QUERY_STATEMENT_TIMEOUT_MS)
        self._row_limit = int(settings.QUERY_ROW_LIMIT)
        self._sem = semaphore or asyncio.Semaphore(settings.MAX_CONCURRENT_QUERIES)
        self._log = get_logger("executor")

    async def execute(self, sql: str) -> ExecutionResult:
        """Run a single read-only statement and return columns/rows/semantics."""
        async with self._sem:
            return await self._run(sql)

    async def _run(self, sql: str) -> ExecutionResult:
        try:
            async with self._pool.acquire() as conn:
                async with conn.transaction(readonly=True):
                    # statement_timeout is the authoritative resource cap
                    # (a row LIMIT alone does not bound server-side work).
                    await conn.execute(f"SET LOCAL statement_timeout = {self._timeout_ms}")
                    stmt = await conn.prepare(sql)
                    columns = [a.name for a in stmt.get_attributes()]
                    cur = await stmt.cursor()
                    fetched = await cur.fetch(self._row_limit + 1)
        except asyncpg.PostgresError as exc:
            # SQLSTATE is a class attribute on asyncpg's typed exceptions, so it
            # is available even when the per-instance ``diag`` is not populated.
            sqlstate = getattr(exc, "sqlstate", None)
            if sqlstate == "57014":
                self._log.error("query_timeout", extra={"fields": {"sqlstate": sqlstate}})
                raise QueryTimedOutError() from None
            if sqlstate is None or sqlstate.startswith("08"):
                self._log.error("db_unavailable", extra={"fields": {"sqlstate": str(sqlstate)}})
                raise DatabaseUnavailableError("The database is temporarily unavailable.") from None
            diag = getattr(exc, "diag", None)
            detail = str(getattr(diag, "message_primary", "") or "")[:200] if diag else ""
            self._log.error("db_error", extra={"fields": {"sqlstate": sqlstate, "detail": detail}})
            raise SQLError() from None
        except (asyncpg.InterfaceError, OSError, asyncio.TimeoutError) as exc:
            self._log.error("db_unavailable", extra={"fields": {"err": type(exc).__name__}})
            raise DatabaseUnavailableError("The database is temporarily unavailable.") from None

        truncated = len(fetched) > self._row_limit
        rows = [tuple(r) for r in fetched[: self._row_limit]]

        if not rows:
            result_case = "empty"
        elif len(rows) == 1 and len(columns) == 1 and rows[0][0] is None:
            result_case = "null_aggregate"
        else:
            result_case = "rows"

        return ExecutionResult(
            columns=columns,
            rows=rows,
            row_count=len(rows),
            truncated=truncated,
            result_case=result_case,
        )
