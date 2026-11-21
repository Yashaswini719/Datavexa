"""Shared test fakes for API tests (no DB / no network needed)."""
from __future__ import annotations

import asyncio
from typing import Optional

from app.db.executor import ExecutionResult
from app.db.schema import SchemaContext
from app.llm.base import LLMResponse
from app.pipeline.orchestrator import PipelineResult


class FakeIntrospector:
    def __init__(self, schema: SchemaContext):
        self._schema = schema

    async def get(self) -> SchemaContext:
        return self._schema


class FakeExecutor:
    def __init__(self, result: Optional[ExecutionResult] = None, error: Optional[Exception] = None):
        self.calls: list[str] = []
        self.result = result
        self.error = error

    async def execute(self, sql: str) -> ExecutionResult:
        self.calls.append(sql)
        if self.error is not None:
            raise self.error
        assert self.result is not None
        return self.result


class TwoModeAdapter:
    """Returns SQL-gen JSON for the sql_generation task and answer text otherwise."""

    def __init__(self, sql_json: str, answer_text: str = "The answer."):
        self._sql = sql_json
        self._ans = answer_text

    async def generate(self, messages, **kw):
        sys_text = next((m.get("content", "") for m in messages if m.get("role") == "system"), "")
        if "TASK: final_answer" in sys_text:
            return LLMResponse(content=self._ans)
        return LLMResponse(content=self._sql)


class RaisingAdapter:
    def __init__(self, error: Exception):
        self._error = error

    async def generate(self, messages, **kw):
        raise self._error


class SlowOrchestrator:
    def __init__(self, delay: float = 0.2):
        self._delay = delay

    async def run(self, question: str) -> PipelineResult:
        await asyncio.sleep(self._delay)
        return PipelineResult(
            status="success", question=question, sql="SELECT 1",
            columns=["a"], rows=[(1,)], row_count=1,
            answer="ok", clarification=None, truncated=False,
        )
