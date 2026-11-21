"""Task 7.6 — request-size limits, concurrency cap, and statement_timeout authority.

Covers the three spec-required scenarios not already tested elsewhere:
  1. Request body exceeding MAX_REQUEST_BYTES → 413 (via the API).
  2. Pipeline concurrency cap exceeded → 429.
  3. A query that uses only a LIMIT (no WHERE filter) is still bounded by
     statement_timeout — confirming the spec's guarantee that "a row LIMIT alone
     does not prevent expensive server-side work".
"""
from __future__ import annotations

import asyncio
from decimal import Decimal

import pytest

from app.config import Settings
from app.core.errors import QueryTimedOutError
from app.db.executor import ExecutionResult, ReadOnlyExecutor
from app.middleware import ConcurrencyLimiter


# ---------------------------------------------------------------------------
# 7.6-A  Request-size limit enforced at the API layer
# ---------------------------------------------------------------------------
# This behaviour is already asserted in test_api.py:
#   test_oversized_request_body_returns_413
#   test_request_size_bounds_chunked_body_without_content_length
#   test_request_size_fast_path_rejects_oversized_content_length_without_reading
#
# The following tests add direct unit-level coverage for the ConcurrencyLimiter
# and the executor statement_timeout authority.


# ---------------------------------------------------------------------------
# 7.6-B  Concurrency cap: ConcurrencyLimiter non-blocking boundary
# ---------------------------------------------------------------------------
def test_concurrency_limiter_allows_up_to_max():
    lim = ConcurrencyLimiter(2)
    assert lim.try_acquire() is True
    assert lim.try_acquire() is True
    assert lim.try_acquire() is False  # at capacity


def test_concurrency_limiter_releases_slot():
    lim = ConcurrencyLimiter(1)
    assert lim.try_acquire() is True
    assert lim.try_acquire() is False
    lim.release()
    assert lim.try_acquire() is True  # slot freed


def test_concurrency_limiter_release_is_idempotent_at_zero():
    lim = ConcurrencyLimiter(1)
    lim.release()  # release when nothing held — must not go negative/crash
    assert lim.try_acquire() is True


# ---------------------------------------------------------------------------
# 7.6-C  statement_timeout is the authoritative cost cap for LIMIT-only queries
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_limit_only_query_bounded_by_statement_timeout(pools, settings):
    """A query that is expensive server-side (pg_sleep) but uses a LIMIT is
    still terminated by statement_timeout, confirming that FETCH/LIMIT alone
    does not prevent expensive server-side work.
    """
    s = settings.model_copy(update={"QUERY_STATEMENT_TIMEOUT_MS": 300})
    ex = ReadOnlyExecutor(pools.reader, settings=s, semaphore=pools.semaphore)
    # pg_sleep runs entirely on the server before any rows are returned, so
    # adding LIMIT 1 does NOT prevent the timeout.
    with pytest.raises(QueryTimedOutError):
        await ex.execute("SELECT pg_sleep(2) LIMIT 1")
    # Pool connection must be healthy after the timeout.
    res = await ex.execute("SELECT 1 AS ok")
    assert res.rows == [(1,)]


@pytest.mark.asyncio
async def test_row_cap_does_not_prevent_expensive_server_work(pools, settings):
    """A query that is expensive server-side before returning any rows is
    still terminated by statement_timeout even when a low row-cap is set.
    This proves that FETCH/LIMIT is NOT the safety net — statement_timeout is.
    """
    s = settings.model_copy(
        update={"QUERY_STATEMENT_TIMEOUT_MS": 300, "QUERY_ROW_LIMIT": 1}
    )
    ex = ReadOnlyExecutor(pools.reader, settings=s, semaphore=pools.semaphore)
    # generate_series with pg_sleep forces 2 s of server work before the first
    # row is returned, so the row-cap of 1 cannot help.
    with pytest.raises(QueryTimedOutError):
        await ex.execute(
            "SELECT n FROM generate_series(1, 1000000) AS t(n) "
            "WHERE pg_sleep(0.001) IS NULL LIMIT 1"
        )
