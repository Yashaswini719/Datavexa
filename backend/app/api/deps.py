"""FastAPI dependencies. Overridable in tests via app.dependency_overrides.

The orchestrator / db_ping are populated by the app lifespan in production; in
tests they are overridden so the suite does not require the lifespan (or the
DB) unless a test explicitly uses the real pools.
"""
from __future__ import annotations

from fastapi import Request

from app.config import Settings
from app.pipeline.orchestrator import TextToSqlOrchestrator


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_orchestrator(request: Request) -> TextToSqlOrchestrator:
    return request.app.state.orchestrator


def get_concurrency_limiter(request: Request):
    return request.app.state.concurrency_limiter


def get_db_ping(request: Request):
    return request.app.state.db_ping
