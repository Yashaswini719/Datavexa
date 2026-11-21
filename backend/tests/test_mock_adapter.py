"""Task 4.2 — mock adapter: deterministic fixtures + grounded final answers."""
from __future__ import annotations

import json

import pytest

from app.llm.base import LLMResponse
from app.llm.mock_adapter import MockLLMAdapter, OCT_SALES_SQL, AUG_SALES_SQL, OCT_COUNT_SQL

SYS_SQL = {"role": "system", "content": "TASK: sql_generation\nYou generate SQL."}
SYS_ANS = {"role": "system", "content": "TASK: final_answer\nAnswer from rows."}


def _user(q: str) -> dict:
    return {"role": "user", "content": q}


@pytest.mark.asyncio
async def test_sql_generation_october_sales_fixture():
    adapter = MockLLMAdapter()
    resp = await adapter.generate([SYS_SQL, _user("What were the total sales in October 2026?")])
    assert isinstance(resp, LLMResponse)
    data = json.loads(resp.content)
    assert data["clarification_needed"] is False
    assert data["sql"] == OCT_SALES_SQL
    assert "status IN ('paid','shipped','completed')" in data["sql"]
    assert "GROUP BY o.currency" in data["sql"]


@pytest.mark.asyncio
async def test_sql_generation_empty_month_fixture():
    adapter = MockLLMAdapter()
    resp = await adapter.generate([SYS_SQL, _user("total sales in august 2026")])
    data = json.loads(resp.content)
    assert data["clarification_needed"] is False
    assert data["sql"] == AUG_SALES_SQL
    assert "2026-08-01" in data["sql"] and "2026-09-01" in data["sql"]


@pytest.mark.asyncio
async def test_sql_generation_count_fixture():
    adapter = MockLLMAdapter()
    resp = await adapter.generate([SYS_SQL, _user("how many orders in october 2026")])
    data = json.loads(resp.content)
    assert data["clarification_needed"] is False
    assert data["sql"] == OCT_COUNT_SQL


@pytest.mark.asyncio
async def test_sql_generation_unsupported_returns_clarification_only():
    adapter = MockLLMAdapter()
    resp = await adapter.generate([SYS_SQL, _user("show me the thing")])
    data = json.loads(resp.content)
    assert data["clarification_needed"] is True
    assert data["sql"] is None
    assert "mock provider only supports" in data["note"].lower()

    # Arbitrary questions never get fabricated SQL.
    resp2 = await adapter.generate([SYS_SQL, _user("delete all customers")])
    data2 = json.loads(resp2.content)
    assert data2["clarification_needed"] is True
    assert data2["sql"] is None


@pytest.mark.asyncio
async def test_sql_generation_is_deterministic():
    adapter = MockLLMAdapter()
    a = await adapter.generate([SYS_SQL, _user("total sales in october 2026")])
    b = await adapter.generate([SYS_SQL, _user("Total Sales In October 2026")])  # case-insensitive
    assert a.content == b.content


def _final_prompt(question, result_case, columns, rows, sql="SELECT 1"):
    return (
        f"QUESTION: {question}\n"
        f"RESULT_CASE: {result_case}\n"
        f"COLUMNS: {json.dumps(columns)}\n"
        f"ROWS: {json.dumps(rows)}\n"
        f"SQL: {sql}"
    )


@pytest.mark.asyncio
async def test_final_answer_uses_actual_rows_not_hardcoded():
    adapter = MockLLMAdapter()
    # The mock must derive the total from the rows it is given.
    prompt = _final_prompt(
        "What were the total sales in October 2026?",
        "rows",
        ["currency", "total_sales"],
        [["USD", "999.99"]],
    )
    resp = await adapter.generate([SYS_ANS, _user(prompt)])
    assert "999.99" in resp.content
    assert "USD" in resp.content
    # Hardcoded value must NOT appear for a different input.
    assert "31965.91" not in resp.content


@pytest.mark.asyncio
async def test_final_answer_october_matches_actual_total():
    adapter = MockLLMAdapter()
    prompt = _final_prompt(
        "What were the total sales in October 2026?",
        "rows",
        ["currency", "total_sales"],
        [["USD", "31965.91"]],
    )
    resp = await adapter.generate([SYS_ANS, _user(prompt)])
    assert "31965.91" in resp.content
    assert "October 2026" in resp.content


@pytest.mark.asyncio
async def test_final_answer_empty_result_case():
    adapter = MockLLMAdapter()
    prompt = _final_prompt(
        "total sales in august 2026", "empty", ["currency", "total_sales"], []
    )
    resp = await adapter.generate([SYS_ANS, _user(prompt)])
    assert "no qualifying sales" in resp.content.lower()
    assert "august 2026" in resp.content.lower()


@pytest.mark.asyncio
async def test_final_answer_null_aggregate_case():
    adapter = MockLLMAdapter()
    prompt = _final_prompt(
        "total sales in august 2026", "null_aggregate", ["sum"], [[None]]
    )
    resp = await adapter.generate([SYS_ANS, _user(prompt)])
    assert "no qualifying sales" in resp.content.lower()


@pytest.mark.asyncio
async def test_final_answer_genuine_zero_case():
    adapter = MockLLMAdapter()
    prompt = _final_prompt(
        "total sales on 2026-06-10", "rows", ["currency", "total_sales"], [["USD", "0.00"]]
    )
    resp = await adapter.generate([SYS_ANS, _user(prompt)])
    assert "0.00" in resp.content
    assert "USD" in resp.content


@pytest.mark.asyncio
async def test_mock_never_makes_network_calls():
    # No httpx client, no API key, no env — must not require anything external.
    adapter = MockLLMAdapter()
    resp = await adapter.generate([SYS_SQL, _user("total sales in october 2026")])
    assert resp.finish_reason == "stop"
