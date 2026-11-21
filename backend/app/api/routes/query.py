"""POST /api/v1/query (Task 6.2).

Validates input, enforces the pipeline concurrency limit around the full
orchestrator run (LLM generation + validation + execution + final answer), and
returns the approved success / clarification shapes. Domain exceptions
propagate to the exception handlers in main.py for status mapping.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.deps import get_concurrency_limiter, get_orchestrator, get_settings
from app.api.models import QueryRequest
from app.api.responses import clarification_response, success_response
from app.config import Settings
from app.core.errors import InvalidQuestionError, RateLimitedError
from app.pipeline.orchestrator import TextToSqlOrchestrator

router = APIRouter()


@router.post("/api/v1/query")
async def query(
    req: QueryRequest,
    request: Request,
    orchestrator: TextToSqlOrchestrator = Depends(get_orchestrator),
    concurrency=Depends(get_concurrency_limiter),
    settings: Settings = Depends(get_settings),
):
    question = req.question

    if not question or not question.strip():
        raise InvalidQuestionError("A question is required.")
    if len(question) > settings.MAX_QUESTION_LENGTH:
        raise InvalidQuestionError("The question is too long.")

    if not concurrency.try_acquire():
        raise RateLimitedError("Too many concurrent requests. Please retry shortly.")
    try:
        result = await orchestrator.run(question)
    finally:
        concurrency.release()

    rid = getattr(request.state, "request_id", "-")
    if result.status == "clarification":
        return clarification_response(result, rid)
    return success_response(result, rid)
