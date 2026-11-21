"""Task 5.6 — orchestrator sequencing: success, clarification, no-exec, failures."""
from __future__ import annotations

import json
from decimal import Decimal

import pytest

from app.config import Settings
from app.core.errors import InvalidQuestionError, LLMError, SQLError, SQLValidationError
from app.db.executor import ExecutionResult
from app.db.schema import SchemaContext
from app.llm.base import LLMResponse
from app.llm.mock_adapter import MockLLMAdapter, OCT_SALES_SQL
from app.pipeline.orchestrator import TextToSqlOrchestrator


class FakeIntrospector:
    def __init__(self, schema: SchemaContext):
        self._schema = schema

    async def get(self) -> SchemaContext:
        return self._schema


class FakeExecutor:
    def __init__(self, result: ExecutionResult | None = None, error: Exception | None = None):
        self.calls: list[str] = []
        self.result = result
        self.error = error

    async def execute(self, sql: str) -> ExecutionResult:
        self.calls.append(sql)
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


class UnsafeAdapter:
    async def generate(self, messages, **kw):
        return LLMResponse(content=json.dumps({"clarification_needed": False, "sql": "DROP TABLE customers", "note": None}))


class RaisingAdapter:
    async def generate(self, messages, **kw):
        raise LLMError("upstream down")


def _make_orchestrator(adapter, executor, schema_context):
    return TextToSqlOrchestrator(adapter, FakeIntrospector(schema_context), executor, Settings())


@pytest.mark.asyncio
async def test_success_sequence(schema_context):
    result = ExecutionResult(
        columns=["currency", "total_sales"],
        rows=[("USD", Decimal("31965.91"))],
        row_count=1, truncated=False, result_case="rows",
    )
    executor = FakeExecutor(result=result)
    orch = _make_orchestrator(MockLLMAdapter(), executor, schema_context)

    pr = await orch.run("What were the total sales in October 2026?")

    assert pr.status == "success"
    assert pr.sql == OCT_SALES_SQL
    assert "status IN ('paid','shipped','completed')" in pr.sql
    assert "GROUP BY o.currency" in pr.sql
    assert pr.rows == [("USD", Decimal("31965.91"))]
    assert "31965.91" in pr.answer
    assert "USD" in pr.answer
    # executor was called exactly once, with the validated SQL
    assert len(executor.calls) == 1
    assert executor.calls[0] == OCT_SALES_SQL


@pytest.mark.asyncio
async def test_clarification_skips_execution(schema_context):
    executor = FakeExecutor()
    orch = _make_orchestrator(MockLLMAdapter(), executor, schema_context)

    pr = await orch.run("show me the thing")

    assert pr.status == "clarification"
    assert pr.sql is None
    assert pr.answer is None
    assert pr.clarification is not None
    assert executor.calls == []  # no SQL executed


@pytest.mark.asyncio
async def test_validation_failure_skips_execution(schema_context):
    executor = FakeExecutor()
    orch = _make_orchestrator(UnsafeAdapter(), executor, schema_context)

    with pytest.raises(SQLValidationError):
        await orch.run("drop the customers table")
    assert executor.calls == []  # DROP never reached the database


@pytest.mark.asyncio
async def test_llm_failure_propagates(schema_context):
    executor = FakeExecutor()
    orch = _make_orchestrator(RaisingAdapter(), executor, schema_context)
    with pytest.raises(LLMError):
        await orch.run("anything")
    assert executor.calls == []


@pytest.mark.asyncio
async def test_executor_failure_propagates(schema_context):
    executor = FakeExecutor(error=SQLError())
    orch = _make_orchestrator(MockLLMAdapter(), executor, schema_context)
    with pytest.raises(SQLError):
        await orch.run("total sales in october 2026")


@pytest.mark.asyncio
async def test_invalid_question_rejected(schema_context):
    executor = FakeExecutor()
    orch = _make_orchestrator(MockLLMAdapter(), executor, schema_context)
    with pytest.raises(InvalidQuestionError):
        await orch.run("")
    with pytest.raises(InvalidQuestionError):
        await orch.run("   ")
    with pytest.raises(InvalidQuestionError):
        await orch.run("x" * (Settings().MAX_QUESTION_LENGTH + 1))
    assert executor.calls == []
