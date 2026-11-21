"""Task 5.5 — answer generator: grounding, decimals, empty/NULL/zero, truncation."""
from __future__ import annotations

from decimal import Decimal

import pytest

from app.core.errors import LLMParseError
from app.db.executor import ExecutionResult
from app.llm.base import LLMResponse
from app.llm.mock_adapter import MockLLMAdapter
from app.pipeline.answer_generator import AnswerGenerator


class _FixedAdapter:
    def __init__(self, content: str):
        self._c = content

    async def generate(self, messages, **kw):
        return LLMResponse(content=self._c)


@pytest.mark.asyncio
async def test_answer_uses_actual_rows():
    gen = AnswerGenerator(MockLLMAdapter())
    result = ExecutionResult(
        columns=["currency", "total_sales"],
        rows=[("USD", Decimal("31965.91"))],
        row_count=1, truncated=False, result_case="rows",
    )
    answer = await gen.generate("What were the total sales in October 2026?", "SELECT 1", result)
    assert "31965.91" in answer
    assert "USD" in answer


@pytest.mark.asyncio
async def test_answer_empty_result_case():
    gen = AnswerGenerator(MockLLMAdapter())
    result = ExecutionResult(
        columns=["currency", "total_sales"], rows=[], row_count=0, truncated=False, result_case="empty"
    )
    answer = await gen.generate("total sales in august 2026", "SELECT 1", result)
    assert "no qualifying sales" in answer.lower()


@pytest.mark.asyncio
async def test_answer_null_aggregate_case():
    gen = AnswerGenerator(MockLLMAdapter())
    result = ExecutionResult(
        columns=["sum"], rows=[(None,)], row_count=1, truncated=False, result_case="null_aggregate"
    )
    answer = await gen.generate("total sales in august 2026", "SELECT 1", result)
    assert "no qualifying sales" in answer.lower()


@pytest.mark.asyncio
async def test_answer_genuine_zero_case():
    gen = AnswerGenerator(MockLLMAdapter())
    result = ExecutionResult(
        columns=["currency", "total_sales"],
        rows=[("USD", Decimal("0.00"))],
        row_count=1, truncated=False, result_case="rows",
    )
    answer = await gen.generate("total sales on 2026-06-10", "SELECT 1", result)
    assert "0.00" in answer
    assert "USD" in answer


@pytest.mark.asyncio
async def test_answer_multiple_currencies_separate():
    gen = AnswerGenerator(MockLLMAdapter())
    result = ExecutionResult(
        columns=["currency", "total_sales"],
        rows=[("USD", Decimal("1.00")), ("EUR", Decimal("2.00"))],
        row_count=2, truncated=False, result_case="rows",
    )
    answer = await gen.generate("total sales in October 2026 by currency", "SELECT 1", result)
    assert "USD" in answer and "EUR" in answer
    assert "1.00" in answer and "2.00" in answer
    # not summed into a single fabricated total
    assert "3.00" not in answer


@pytest.mark.asyncio
async def test_answer_notes_truncation_without_claiming_completeness():
    rows = [(i, f"n{i}") for i in range(1, 9)]
    result = ExecutionResult(
        columns=["customer_id", "first_name"], rows=rows, row_count=8, truncated=True, result_case="rows"
    )
    gen = AnswerGenerator(MockLLMAdapter(), row_limit=5)
    answer = await gen.generate("list customers", "SELECT * FROM customers", result)
    assert "truncat" in answer.lower() or "sample" in answer.lower()


@pytest.mark.asyncio
async def test_empty_model_response_rejected():
    gen = AnswerGenerator(_FixedAdapter(""))
    result = ExecutionResult(columns=["a"], rows=[(1,)], row_count=1, truncated=False, result_case="rows")
    with pytest.raises(LLMParseError):
        await gen.generate("q", "SELECT 1", result)
