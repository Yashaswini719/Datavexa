"""Task 5.3 — SQL generator: prompt build, LLM call, JSON parsing."""
from __future__ import annotations

import json

import pytest

from app.core.errors import LLMParseError
from app.llm.base import LLMResponse
from app.llm.mock_adapter import MockLLMAdapter, OCT_SALES_SQL, OCT_COUNT_SQL
from app.pipeline.sql_generator import SqlGenerator


class _FixedAdapter:
    def __init__(self, content: str):
        self._c = content

    async def generate(self, messages, **kw):
        return LLMResponse(content=self._c)


@pytest.mark.asyncio
async def test_generates_october_sales_sql(schema_context):
    gen = SqlGenerator(MockLLMAdapter())
    res = await gen.generate("What were the total sales in October 2026?", schema_context)
    assert res.clarification_needed is False
    assert res.sql == OCT_SALES_SQL


@pytest.mark.asyncio
async def test_generates_count_sql(schema_context):
    gen = SqlGenerator(MockLLMAdapter())
    res = await gen.generate("how many orders in october 2026", schema_context)
    assert res.sql == OCT_COUNT_SQL


@pytest.mark.asyncio
async def test_clarification_propagates(schema_context):
    payload = json.dumps({"clarification_needed": True, "sql": None, "note": "Please clarify 'sales'."})
    gen = SqlGenerator(_FixedAdapter(payload))
    res = await gen.generate("show me the thing", schema_context)
    assert res.clarification_needed is True
    assert res.sql is None
    assert res.note == "Please clarify 'sales'."


@pytest.mark.asyncio
async def test_malformed_json_raises(schema_context):
    gen = SqlGenerator(_FixedAdapter("not json at all"))
    with pytest.raises(LLMParseError):
        await gen.generate("anything", schema_context)


@pytest.mark.asyncio
async def test_missing_clarification_field_raises(schema_context):
    gen = SqlGenerator(_FixedAdapter(json.dumps({"sql": "SELECT 1"})))
    with pytest.raises(LLMParseError):
        await gen.generate("anything", schema_context)


@pytest.mark.asyncio
async def test_clarification_false_but_no_sql_raises(schema_context):
    gen = SqlGenerator(_FixedAdapter(json.dumps({"clarification_needed": False, "sql": None})))
    with pytest.raises(LLMParseError):
        await gen.generate("anything", schema_context)


@pytest.mark.asyncio
async def test_tolerates_markdown_fence(schema_context):
    payload = "```json\n" + json.dumps({"clarification_needed": False, "sql": "SELECT 1", "note": None}) + "\n```"
    gen = SqlGenerator(_FixedAdapter(payload))
    res = await gen.generate("anything", schema_context)
    assert res.sql == "SELECT 1"


@pytest.mark.asyncio
async def test_tolerates_surrounding_prose(schema_context):
    obj = json.dumps({"clarification_needed": False, "sql": "SELECT 1", "note": None})
    gen = SqlGenerator(_FixedAdapter(f"Here is the query:\n{obj}\nHope that helps."))
    res = await gen.generate("anything", schema_context)
    assert res.sql == "SELECT 1"
