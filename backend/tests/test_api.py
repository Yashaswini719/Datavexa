"""Task 6.5 — API tests via httpx + ASGITransport (no lifespan needed).

Covers all 17 required cases. Real-DB cases use the pools fixture + mock LLM;
fake cases use test doubles from tests._fakes.
"""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from decimal import Decimal

import httpx
import pytest
from httpx import ASGITransport

from app.api import deps
from app.config import Settings
from app.core.errors import DatabaseUnavailableError, LLMError, SQLValidationError
from app.db.executor import ExecutionResult
from app.db.schema import SchemaIntrospector
from app.llm.mock_adapter import MockLLMAdapter
from app.main import create_app
from app.pipeline.orchestrator import TextToSqlOrchestrator
from tests._fakes import FakeExecutor, FakeIntrospector, RaisingAdapter, SlowOrchestrator, TwoModeAdapter

OK_SQL_JSON = json.dumps({"clarification_needed": False, "sql": "SELECT 1", "note": None})
CLAR_JSON = json.dumps({"clarification_needed": True, "sql": None, "note": "Please clarify."})
DROP_JSON = json.dumps({"clarification_needed": False, "sql": "DROP TABLE customers", "note": None})


def _real_orchestrator(pools, settings):
    intro = SchemaIntrospector(pools.introspect, allowed=settings.allowed_tables, ttl_s=settings.SCHEMA_CACHE_TTL_S)
    return TextToSqlOrchestrator(MockLLMAdapter(), intro, pools.executor, settings)


def build_app(settings=None, orchestrator=None, db_ping=None):
    app = create_app(settings or Settings())
    if orchestrator is not None:
        app.dependency_overrides[deps.get_orchestrator] = lambda: orchestrator
    if db_ping is not None:
        app.dependency_overrides[deps.get_db_ping] = lambda: db_ping
    return app


@asynccontextmanager
async def _client(app):
    async with httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def _ok_ping():
    return True


async def _bad_ping():
    raise RuntimeError("db down")


def _success_orchestrator(schema_context):
    adapter = TwoModeAdapter(OK_SQL_JSON, "The answer is 1.")
    executor = FakeExecutor(
        ExecutionResult(columns=["a"], rows=[(1,)], row_count=1, truncated=False, result_case="rows")
    )
    return TextToSqlOrchestrator(adapter, FakeIntrospector(schema_context), executor, Settings())


# ---------------------------------------------------------------------------
# 1. GET /health
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_health_ok(schema_context):
    app = build_app(db_ping=_ok_ping)
    async with _client(app) as c:
        r = await c.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert r.json()["components"]["database"] == "ok"
    assert r.headers.get("x-request-id")


@pytest.mark.asyncio
async def test_health_degraded(schema_context):
    app = build_app(db_ping=_bad_ping)
    async with _client(app) as c:
        r = await c.get("/health")
    assert r.status_code == 503
    assert r.json()["status"] == "degraded"


# ---------------------------------------------------------------------------
# 2/3/16. Successful October query + exact Decimal
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_october_sales_success_and_decimal(pools, settings):
    app = build_app(settings, orchestrator=_real_orchestrator(pools, settings))
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": "What were the total sales in October 2026?"})
    body = r.json()
    assert r.status_code == 200
    assert body["status"] == "success"
    assert "status IN ('paid','shipped','completed')" in body["sql"]
    assert body["columns"] == ["currency", "total_sales"]
    assert body["row_count"] == 1
    assert body["truncated"] is False
    assert body["rows"] == [["USD", "31965.91"]]  # Decimal serialized as exact string
    assert "31965.91" in body["answer"]
    assert body["request_id"]
    assert r.headers["x-request-id"] == body["request_id"]


# ---------------------------------------------------------------------------
# 4. Clarification
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_clarification_response(schema_context):
    orch = TextToSqlOrchestrator(TwoModeAdapter(CLAR_JSON), FakeIntrospector(schema_context), FakeExecutor(), Settings())
    app = build_app(orchestrator=orch)
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": "show me the thing"})
    body = r.json()
    assert r.status_code == 200
    assert body["status"] == "clarification"
    assert body["sql"] is None
    assert body["answer"] is None
    assert body["clarification"]
    assert body["rows"] == []


# ---------------------------------------------------------------------------
# 5. Empty-month response
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_empty_month_response(pools, settings):
    app = build_app(settings, orchestrator=_real_orchestrator(pools, settings))
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": "total sales in august 2026"})
    body = r.json()
    assert r.status_code == 200
    assert body["status"] == "success"
    assert body["rows"] == []
    assert body["row_count"] == 0
    assert "no qualifying sales" in body["answer"].lower()


# ---------------------------------------------------------------------------
# 6. Invalid JSON and missing question
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_invalid_json_returns_400(schema_context):
    app = build_app(orchestrator=_success_orchestrator(schema_context))
    async with _client(app) as c:
        r = await c.post("/api/v1/query", content=b"not-json", headers={"content-type": "application/json"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "invalid_question"


@pytest.mark.asyncio
async def test_missing_question_returns_400(schema_context):
    app = build_app(orchestrator=_success_orchestrator(schema_context))
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "invalid_question"


# ---------------------------------------------------------------------------
# 7. Empty and oversized questions
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_empty_question_returns_400(schema_context):
    app = build_app(orchestrator=_success_orchestrator(schema_context))
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": "   "})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "invalid_question"


@pytest.mark.asyncio
async def test_oversized_question_returns_400(schema_context):
    app = build_app(orchestrator=_success_orchestrator(schema_context))
    big = "x" * (Settings().MAX_QUESTION_LENGTH + 1)
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": big})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "invalid_question"


# ---------------------------------------------------------------------------
# 8. Oversized request body
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_oversized_request_body_returns_413(schema_context):
    settings = Settings(MAX_REQUEST_BYTES=256)
    orch = _success_orchestrator(schema_context)
    app = build_app(settings, orchestrator=orch)
    big = "x" * 400  # body well over 256 bytes but under MAX_QUESTION_LENGTH
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": big})
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "request_too_large"


# ---------------------------------------------------------------------------
# 9. Unsafe generated SQL -> 422, not executed
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_unsafe_sql_returns_422_and_not_executed(schema_context):
    spy = FakeExecutor()
    orch = TextToSqlOrchestrator(TwoModeAdapter(DROP_JSON), FakeIntrospector(schema_context), spy, Settings())
    app = build_app(orchestrator=orch)
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": "delete all customers"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "sql_validation_failed"
    assert spy.calls == []  # DROP never reached the database


# ---------------------------------------------------------------------------
# 10. LLM failure -> 502
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_llm_failure_returns_502(schema_context):
    orch = TextToSqlOrchestrator(RaisingAdapter(LLMError("upstream down")), FakeIntrospector(schema_context), FakeExecutor(), Settings())
    app = build_app(orchestrator=orch)
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": "anything"})
    assert r.status_code == 502
    assert r.json()["error"]["code"] == "llm_error"


# ---------------------------------------------------------------------------
# 11. Database failure -> 503
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_database_failure_returns_503(schema_context):
    orch = TextToSqlOrchestrator(
        TwoModeAdapter(OK_SQL_JSON, "ans"),
        FakeIntrospector(schema_context),
        FakeExecutor(error=DatabaseUnavailableError("The database is temporarily unavailable.")),
        Settings(),
    )
    app = build_app(orchestrator=orch)
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": "anything"})
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "database_unavailable"


# ---------------------------------------------------------------------------
# 12. Rate limiting
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_rate_limiting_returns_429(schema_context):
    settings = Settings(RATE_LIMIT_RPM=1, RATE_LIMIT_BURST=1)
    app = build_app(settings, orchestrator=_success_orchestrator(schema_context))
    async with _client(app) as c:
        r1 = await c.post("/api/v1/query", json={"question": "q1"})
        r2 = await c.post("/api/v1/query", json={"question": "q2"})
    assert r1.status_code == 200
    assert r2.status_code == 429
    assert r2.json()["error"]["code"] == "rate_limited"


# ---------------------------------------------------------------------------
# 13. Concurrency limiting
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_concurrency_limiting_returns_429(schema_context):
    settings = Settings(MAX_CONCURRENT_QUERIES=1)
    app = build_app(settings, orchestrator=SlowOrchestrator(0.2))
    async with _client(app) as c:
        r1, r2 = await asyncio.gather(
            c.post("/api/v1/query", json={"question": "q1"}),
            c.post("/api/v1/query", json={"question": "q2"}),
        )
    codes = sorted([r1.status_code, r2.status_code])
    assert codes == [200, 429]
    rl = r1 if r1.status_code == 429 else r2
    assert rl.json()["error"]["code"] == "rate_limited"


# ---------------------------------------------------------------------------
# 14. CORS behavior
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_cors_allowed_origin_gets_header(schema_context):
    settings = Settings(CORS_ALLOW_ORIGINS="http://localhost:3000")
    app = build_app(settings, orchestrator=_success_orchestrator(schema_context))
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": "q"}, headers={"origin": "http://localhost:3000"})
    assert r.headers.get("access-control-allow-origin") == "http://localhost:3000"


@pytest.mark.asyncio
async def test_cors_disallowed_origin_no_header(schema_context):
    settings = Settings(CORS_ALLOW_ORIGINS="http://localhost:3000")
    app = build_app(settings, orchestrator=_success_orchestrator(schema_context))
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": "q"}, headers={"origin": "http://evil.com"})
    assert "access-control-allow-origin" not in r.headers


@pytest.mark.asyncio
async def test_cors_preflight(schema_context):
    settings = Settings(CORS_ALLOW_ORIGINS="http://localhost:3000")
    app = build_app(settings, orchestrator=_success_orchestrator(schema_context))
    async with _client(app) as c:
        r = await c.options(
            "/api/v1/query",
            headers={
                "origin": "http://localhost:3000",
                "access-control-request-method": "POST",
                "access-control-request-headers": "content-type",
            },
        )
    assert r.status_code == 200
    assert "access-control-allow-methods" in r.headers


# ---------------------------------------------------------------------------
# 15. Request ID propagation
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_request_id_propagation(schema_context):
    app = build_app(orchestrator=_success_orchestrator(schema_context))
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": "q"})
    body = r.json()
    assert body["request_id"]
    assert r.headers["x-request-id"] == body["request_id"]


@pytest.mark.asyncio
async def test_request_id_in_error_responses(schema_context):
    app = build_app(orchestrator=_success_orchestrator(schema_context))
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": "   "})
    body = r.json()
    assert r.headers["x-request-id"]
    assert body["error"]["request_id"] == r.headers["x-request-id"]


# ---------------------------------------------------------------------------
# 17. No credential leakage
# ---------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_no_credential_leakage_success(pools, settings):
    app = build_app(settings, orchestrator=_real_orchestrator(pools, settings))
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": "What were the total sales in October 2026?"})
    secrets = ["intropw", "readerpw", "ownerpw", "adminpw", "sk-", "Bearer ", "password"]
    blob = r.text + "".join(f"{k}={v}" for k, v in r.headers.items())
    for s in secrets:
        assert s not in blob


@pytest.mark.asyncio
async def test_no_credential_leakage_error(schema_context):
    orch = TextToSqlOrchestrator(RaisingAdapter(LLMError("upstream down")), FakeIntrospector(schema_context), FakeExecutor(), Settings())
    app = build_app(orchestrator=orch)
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": "anything"})
    blob = r.text + "".join(f"{k}={v}" for k, v in r.headers.items())
    for s in ["intropw", "readerpw", "ownerpw", "adminpw", "sk-", "Bearer ", "password"]:
        assert s not in blob


@pytest.mark.asyncio
async def test_error_envelope_shape(schema_context):
    app = build_app(orchestrator=_success_orchestrator(schema_context))
    async with _client(app) as c:
        r = await c.post("/api/v1/query", json={"question": "   "})
    body = r.json()
    assert set(body.keys()) == {"error"}
    assert set(body["error"].keys()) == {"code", "message", "request_id"}


# ---------------------------------------------------------------------------
# Hardening: bounded request-body enforcement (missing Content-Length / chunked)
# ---------------------------------------------------------------------------
from app.middleware import RequestSizeMiddleware  # noqa: E402


def _scope(headers=None, state=None, path="/api/v1/query", method="POST"):
    return {
        "type": "http",
        "path": path,
        "method": method,
        "headers": headers or [],
        "client": ("127.0.0.1", 0),
        "state": state if state is not None else {"request_id": "abc123"},
    }


@pytest.mark.asyncio
async def test_request_size_bounds_chunked_body_without_content_length():
    """Oversized streamed body with NO Content-Length is still rejected (413)."""
    called = {"app": False}

    async def app(scope, receive, send):
        called["app"] = True  # should never run

    mw = RequestSizeMiddleware(app, max_bytes=10, path="/api/v1/query")
    chunks = [b"12345", b"12345", b"12345"]  # 15 bytes across chunks, no CL header
    idx = {"i": 0}
    sent = []

    async def receive():
        if idx["i"] < len(chunks):
            c = chunks[idx["i"]]
            idx["i"] += 1
            return {"type": "http.request", "body": c, "more_body": idx["i"] < len(chunks)}
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await mw(_scope(headers=[]), receive, send)

    assert called["app"] is False
    start = next(m for m in sent if m["type"] == "http.response.start")
    assert start["status"] == 413
    assert any(k.lower() == b"x-request-id" and v == b"abc123" for k, v in start["headers"])
    body = next(m for m in sent if m["type"] == "http.response.body")
    payload = json.loads(body["body"])
    assert payload["error"]["code"] == "request_too_large"
    assert payload["error"]["request_id"] == "abc123"


@pytest.mark.asyncio
async def test_request_size_fast_path_rejects_oversized_content_length_without_reading():
    called = {"app": False, "receive": 0}

    async def app(scope, receive, send):
        called["app"] = True

    mw = RequestSizeMiddleware(app, max_bytes=10, path="/api/v1/query")
    sent = []

    async def receive():
        called["receive"] += 1
        return {"type": "http.request", "body": b"x" * 100, "more_body": False}

    async def send(message):
        sent.append(message)

    await mw(_scope(headers=[(b"content-length", b"100")]), receive, send)

    assert called["app"] is False
    assert called["receive"] == 0  # fast path: body never read
    assert next(m for m in sent if m["type"] == "http.response.start")["status"] == 413


@pytest.mark.asyncio
async def test_request_size_re_injects_small_chunked_body_intact():
    captured = {"body": b"", "app": False}

    async def app(scope, receive, send):
        captured["app"] = True
        body = b""
        while True:
            m = await receive()
            body += m.get("body", b"")
            if not m.get("more_body", False):
                break
        captured["body"] = body
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    mw = RequestSizeMiddleware(app, max_bytes=100, path="/api/v1/query")
    chunks = [b"he", b"llo"]  # 5 bytes, chunked
    idx = {"i": 0}

    async def receive():
        if idx["i"] < len(chunks):
            c = chunks[idx["i"]]
            idx["i"] += 1
            return {"type": "http.request", "body": c, "more_body": idx["i"] < len(chunks)}
        return {"type": "http.request", "body": b"", "more_body": False}

    sent = []

    async def send(message):
        sent.append(message)

    await mw(_scope(headers=[(b"content-length", b"5")]), receive, send)
    assert captured["app"] is True
    assert captured["body"] == b"hello"  # re-injected body preserved exactly


@pytest.mark.asyncio
async def test_api_oversized_streamed_body_no_content_length_returns_413(schema_context):
    settings = Settings(MAX_REQUEST_BYTES=256)
    app = build_app(settings, orchestrator=_success_orchestrator(schema_context))

    async def big():
        for _ in range(50):
            yield b"x" * 100  # 5000 bytes streamed (chunked, no Content-Length)

    async with _client(app) as c:
        r = await c.post("/api/v1/query", content=big(), headers={"content-type": "application/json"})
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "request_too_large"
    assert r.headers.get("x-request-id")


@pytest.mark.asyncio
async def test_api_small_streamed_body_no_content_length_succeeds(schema_context):
    settings = Settings(MAX_REQUEST_BYTES=8192)
    app = build_app(settings, orchestrator=_success_orchestrator(schema_context))

    async def body():
        yield b'{"question": "q"}'  # chunked, no Content-Length, under limit

    async with _client(app) as c:
        r = await c.post("/api/v1/query", content=body(), headers={"content-type": "application/json"})
    assert r.status_code == 200
    assert r.json()["status"] == "success"


@pytest.mark.asyncio
async def test_api_malformed_json_returns_400_not_413(schema_context):
    # A small but malformed body must be rejected as invalid input (400), not size (413).
    app = build_app(orchestrator=_success_orchestrator(schema_context))
    async with _client(app) as c:
        r = await c.post("/api/v1/query", content=b'{bad json}', headers={"content-type": "application/json"})
    assert r.status_code == 400
    assert r.json()["error"]["code"] == "invalid_question"


@pytest.mark.asyncio
async def test_cors_preflight_carries_request_id(schema_context):
    settings = Settings(CORS_ALLOW_ORIGINS="http://localhost:3000")
    app = build_app(settings, orchestrator=_success_orchestrator(schema_context))
    async with _client(app) as c:
        r = await c.options(
            "/api/v1/query",
            headers={
                "origin": "http://localhost:3000",
                "access-control-request-method": "POST",
                "access-control-request-headers": "content-type",
            },
        )
    assert r.status_code == 200
    assert "access-control-allow-methods" in r.headers
    assert r.headers.get("x-request-id")  # preflight now carries a request id
