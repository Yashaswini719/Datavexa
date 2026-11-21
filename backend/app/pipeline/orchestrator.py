"""Pipeline orchestrator (Task 5.6).

Sequences: question -> SchemaContext -> SQL generator -> clarification check ->
SQL validator -> read-only executor -> answer generator -> structured result.

Guarantees:
  * No SQL is executed when clarification is requested.
  * No SQL is executed when validation fails.
  * No agentic correction or retries; domain exceptions propagate for the
    Task 6 API layer to map to HTTP status codes.
  * Each stage (generate, validate, execute, answer) is independently testable.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from app.config import Settings
from app.core.errors import InvalidQuestionError
from app.db.executor import ReadOnlyExecutor
from app.db.schema import SchemaIntrospector
from app.llm.base import LLMAdapter
from app.pipeline.answer_generator import AnswerGenerator
from app.pipeline.sql_generator import SqlGenerator
from app.pipeline.sql_validator import validate_sql


@dataclass(frozen=True)
class PipelineResult:
    status: str  # "success" | "clarification"
    question: str
    sql: str | None
    columns: list[str]
    rows: list[tuple]
    row_count: int
    answer: str | None
    clarification: str | None
    truncated: bool


class TextToSqlOrchestrator:
    def __init__(
        self,
        adapter: LLMAdapter,
        introspector: SchemaIntrospector,
        executor: ReadOnlyExecutor,
        settings: Settings,
    ) -> None:
        self._settings = settings
        self._introspector = introspector
        self._executor = executor
        self._sql_generator = SqlGenerator(adapter)
        self._answer_generator = AnswerGenerator(adapter)

    async def run(self, question: str) -> PipelineResult:
        _validate_question(question, self._settings.MAX_QUESTION_LENGTH)

        schema = await self._introspector.get()

        generated = await self._sql_generator.generate(question, schema)
        if generated.clarification_needed:
            return PipelineResult(
                status="clarification",
                question=question,
                sql=None,
                columns=[],
                rows=[],
                row_count=0,
                answer=None,
                clarification=generated.note,
                truncated=False,
            )

        validated = validate_sql(generated.sql, self._settings.allowed_tables)
        result = await self._executor.execute(validated.sql)
        answer = await self._answer_generator.generate(question, validated.sql, result)

        return PipelineResult(
            status="success",
            question=question,
            sql=validated.sql,
            columns=list(result.columns),
            rows=list(result.rows),
            row_count=result.row_count,
            answer=answer,
            clarification=None,
            truncated=result.truncated,
        )


def _validate_question(question: str, max_length: int) -> None:
    if not isinstance(question, str) or not question.strip():
        raise InvalidQuestionError("A question is required.")
    if len(question) > max_length:
        raise InvalidQuestionError("The question is too long.")
