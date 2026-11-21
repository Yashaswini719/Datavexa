"""Final-answer generator (Task 5.5).

Builds the final-answer prompt from the executed SQL + actual ExecutionResult,
calls the configured LLM adapter, and returns grounded answer text. Numeric
accuracy is preserved (decimals are sent as strings in the prompt). Empty,
NULL-aggregate, genuine-zero, and truncated results are handled by the prompt.
Empty/malformed model responses are rejected. No credentials or internal
errors are exposed.
"""
from __future__ import annotations

from app.core.errors import LLMParseError
from app.db.executor import ExecutionResult
from app.llm.base import LLMAdapter
from app.prompts.final_answer import ANSWER_PROMPT_ROW_LIMIT, build_final_answer_messages


class AnswerGenerator:
    def __init__(self, adapter: LLMAdapter, *, row_limit: int = ANSWER_PROMPT_ROW_LIMIT) -> None:
        self._adapter = adapter
        self._row_limit = row_limit

    async def generate(self, question: str, sql: str, result: ExecutionResult) -> str:
        messages = build_final_answer_messages(question, sql, result, self._row_limit)
        resp = await self._adapter.generate(messages)
        answer = (resp.content or "").strip()
        if not answer:
            raise LLMParseError("The AI service returned an empty answer.")
        return answer
