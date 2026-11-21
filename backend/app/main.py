"""FastAPI application (Task 6).

Creates the app, wires the Task 3 pools, Task 4 LLM factory, and Task 5
orchestrator through a lifespan; configures CORS; and registers middleware
(request id, request size, rate limit) plus exception handlers that map domain
exceptions to the approved error envelope and HTTP status codes.

The running application uses only app_introspect / app_reader credentials;
admin/owner credentials are never loaded here. Default LLM provider is mock.
"""
from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.api import deps
from app.api.responses import error_response
from app.api.routes import health, query
from app.config import Settings, settings as default_settings
from app.core.errors import (
    AppError,
    DatabaseUnavailableError,
    InvalidQuestionError,
    LLMError,
    RateLimitedError,
    SQLError,
    SQLValidationError,
)
from app.core.logging import get_logger
from app.db.connections import close_pools, init_pools
from app.db.schema import SchemaIntrospector
from app.llm.factory import get_adapter
from app.middleware import (
    ConcurrencyLimiter,
    InMemoryRateLimiter,
    RateLimitMiddleware,
    RequestIdMiddleware,
    RequestSizeMiddleware,
)
from app.pipeline.orchestrator import TextToSqlOrchestrator

_log = get_logger("app")


def _make_db_ping(engine):
    async def ping():
        try:
            async with engine.connect() as conn:
                await conn.scalar(text("SELECT 1"))
            return True
        except Exception:
            return False

    return ping


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = app.state.settings
    pools = await init_pools(settings)
    adapter = get_adapter(settings)  # defaults to mock when no provider/key configured
    introspector = SchemaIntrospector(
        pools.introspect, allowed=settings.allowed_tables, ttl_s=settings.SCHEMA_CACHE_TTL_S
    )
    app.state.pools = pools
    app.state.orchestrator = TextToSqlOrchestrator(adapter, introspector, pools.executor, settings)
    app.state.db_ping = _make_db_ping(pools.introspect)
    _log.info("app_started", extra={"fields": {"llm_provider": settings.LLM_PROVIDER}})
    try:
        yield
    finally:
        await close_pools(pools)
        _log.info("app_stopped")


def _status_for(exc: AppError) -> int:
    if isinstance(exc, InvalidQuestionError):
        return 400
    if isinstance(exc, SQLValidationError):
        return 422
    if isinstance(exc, DatabaseUnavailableError):
        return 503
    if isinstance(exc, SQLError):
        return 502
    if isinstance(exc, LLMError):  # includes LLMParseError
        return 502
    if isinstance(exc, RateLimitedError):
        return 429
    return 500


async def _app_error_handler(request: Request, exc: AppError):
    rid = getattr(request.state, "request_id", "-")
    return error_response(getattr(exc, "code", "internal_error"), str(exc), rid, _status_for(exc))


async def _validation_error_handler(request: Request, exc: RequestValidationError):
    rid = getattr(request.state, "request_id", "-")
    return error_response("invalid_question", "The question is missing or the request is invalid.", rid, 400)


async def _unhandled_error_handler(request: Request, exc: Exception):
    rid = getattr(request.state, "request_id", "-")
    _log.exception("unhandled_error", extra={"fields": {"request_id": rid, "err": type(exc).__name__}})
    return error_response("internal_error", "An unexpected error occurred.", rid, 500)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or default_settings
    app = FastAPI(title="Text-to-SQL API", version="0.1.0", lifespan=lifespan, debug=False)

    app.state.settings = settings
    app.state.concurrency_limiter = ConcurrencyLimiter(settings.MAX_CONCURRENT_QUERIES)
    rate_limiter = InMemoryRateLimiter(settings.RATE_LIMIT_RPM, settings.RATE_LIMIT_BURST)
    app.state.rate_limiter = rate_limiter
    # Populated by lifespan in production; overridden in tests.
    app.state.orchestrator = None
    app.state.db_ping = None

    # Middleware: added inner-first; RequestId added last -> OUTERMOST so EVERY
    # response (incl. CORS preflight, 413, 429) carries X-Request-Id.
    # Request order: RequestId -> CORS -> RateLimit -> RequestSize -> app
    app.add_middleware(RequestSizeMiddleware, max_bytes=settings.MAX_REQUEST_BYTES, path="/api/v1/query")
    app.add_middleware(RateLimitMiddleware, limiter=rate_limiter, path="/api/v1/query")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["*"],
        allow_credentials=False,
    )
    app.add_middleware(RequestIdMiddleware)

    # Exception handlers -> approved error envelope.
    app.add_exception_handler(AppError, _app_error_handler)
    app.add_exception_handler(RequestValidationError, _validation_error_handler)
    app.add_exception_handler(Exception, _unhandled_error_handler)

    app.include_router(health.router)
    app.include_router(query.router)
    return app


app = create_app()
