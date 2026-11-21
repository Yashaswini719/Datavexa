# Tasks: Text-to-SQL Phase 1

Tasks are sequential and independently testable. Each task ends with a verification step before moving on. The original 11-task sequence is preserved; refinements add subtasks and verification criteria only.

## 1. Project Scaffolding & Config

- [ ] 1.1 Create repo root files: `.gitignore`, root `.env.example`, `README.md` (stubs; finalized in task 11).
- [ ] 1.2 Create `backend/pyproject.toml` (Python 3.12, FastAPI, Pydantic v2, pydantic-settings, asyncpg, SQLAlchemy 2.x, pglast, httpx, slowapi or in-mem rate-limit, pytest, pytest-asyncio, respx).
- [ ] 1.3 Create `backend/app/config.py` (Pydantic Settings). Expose **only runtime creds**: `app_introspect` + `app_reader` connection configs. Also expose limits/timeouts/LLM/CORS/rate-limit/concurrency. **Do not** expose `app_owner`/superuser connection config here (owner creds live in `DB_OWNER_*`, read only by `init_db.py`). Include `MAX_REQUEST_BYTES`, `MAX_QUESTION_LENGTH`, `RATE_LIMIT_RPM`, `RATE_LIMIT_BURST`, `MAX_CONCURRENT_QUERIES`, `LLM_MAX_TOKENS_PER_REQUEST`/`LLM_MAX_REQUESTS_PER_MINUTE`/`LLM_MONTHLY_CAP`.
- [ ] 1.4 Create `backend/app/core/logging.py` (JSON logging + request-id) and `backend/app/core/errors.py` (domain exceptions incl. `RateLimitedError`).
- [ ] 1.5 Create `backend/.env.example` (documents `DB_OWNER_*`, `DB_INTROSPECT_*`, `DB_READER_*`, limits, LLM, CORS, `NEXT_PUBLIC_API_URL`) and `backend/.dockerignore`.
- [ ] Verify: `python -c "from app.config import settings; print(settings)"` loads with defaults and contains **no** owner/superuser connection field.

## 2. Database Schema, Roles & Seed

- [x] 2.1 Write `backend/db/schema.sql` (DDL for customers, products, orders, order_items with PKs/FKs/checks/`currency`).
- [x] 2.2 Write `backend/db/roles.sql` creating **three** roles: `app_owner` (DDL+seed), `app_introspect` (catalog `SELECT` only), `app_reader` (table `SELECT` only). Grant/revoke per design §5; explicitly `REVOKE` write/DDL on all roles except owner; `REVOKE` admin function access.
- [x] 2.3 Write `backend/db/seed.sql` (deterministic data Jan–Nov 2026 incl. October 2026 with known reproducible totals; include a deliberately empty month and a genuine-zero scenario for result-semantics tests).
- [x] 2.4 Write `backend/scripts/init_db.py` (idempotent: connect via `DB_OWNER_*`, ensure DB, create roles, run schema+seed as `app_owner`). Reads owner creds from the `DB_OWNER_*` namespace only; not importable by the app.
- [x] Verify: ran against PostgreSQL 16.16 (Docker); 23/23 checks passed on two consecutive init runs (idempotent, no duplicates). Tables + 4 PKs + 3 FKs present; Oct 2026 has 54 orders / 33 eligible; October total = USD 31,965.91 (computed from DB, not hardcoded); empty-result (August GROUP BY → 0 rows), NULL aggregate (August no-GROUP BY → 1 NULL row), and genuine zero (2026-06-10 → USD 0.00) all reproduced; `app_introspect` reads catalogs + tables but cannot INSERT/UPDATE/DELETE/CREATE; `app_reader` SELECTs but cannot INSERT/UPDATE/DELETE/TRUNCATE/DROP; runtime roles confirmed NOSUPERUSER/NOCREATEDB/NOCREATEROLE.

## 3. Database Connections & Introspection

- [x] 3.1 Implement `backend/app/db/connections.py` — async `introspect` (SQLAlchemy async engine) + `readonly` (asyncpg pool) pools only (no owner pool). Lifecycle in FastAPI lifespan via `db_lifespan` context manager.
- [x] 3.2 Implement `backend/app/db/schema.py` — catalog introspection via `app_introspect` → `SchemaContext` (tables, columns, types, PKs, FKs); restricted to the 4 approved tables; in-memory cache with TTL; includes the documented sales metric + currency/date conventions.
- [x] 3.3 Implement `backend/app/db/executor.py` — `BEGIN READ ONLY`, `SET LOCAL statement_timeout`, `FETCH`-capped execution, **concurrency semaphore around execution**, sanitized error mapping, returns columns+rows+row_count+result_case. **Preserves `null` vs `0.00` vs empty** (Decimal preserved, no float). statement_timeout is the authoritative cost cap (row cap is secondary).
- [x] Verify: 16/16 pytest checks pass against PostgreSQL 16.16 (seeded container). Pool startup+shutdown; introspection returns exactly the 4 approved tables with columns/PKs/FKs + metric/currency semantics; executor cannot write (INSERT → `SQLError`, read-only txn), returns capped rows (`truncated=True`), statement timeout → `QueryTimedOutError` (connection recovers), and `null`/`0.00`/empty are distinguishable; October 2026 revenue == `Decimal('31965.91')` exactly; concurrency semaphore serializes (capacity 1 → ~0.6s for two 0.3s sleeps). Seed integrity preserved (40 customers, October total unchanged).

## 4. LLM Adapter Layer

- [x] 4.1 Define `backend/app/llm/base.py` (`LLMAdapter` Protocol + `LLMResponse`, standard `Message` format, helpers). Configurable model/temperature/timeout/max-token limits; provider-independent errors via `LLMError`/`LLMParseError`.
- [x] 4.2 Implement `backend/app/llm/mock_adapter.py` — deterministic, **documented-fixture** responses (design §9.2 table: Oct 2026 sales, August empty-month, Oct order count, clarification). Non-fixture input returns a deterministic clarification; the mock **never fabricates SQL for arbitrary questions**. Final answers are grounded in the actual rows passed in the prompt (no hardcoded October total).
- [x] 4.3 Implement `backend/app/llm/openai_adapter.py` (OpenAI-compatible `/chat/completions` via `httpx.AsyncClient`; lazy client; timeout from `LLM_REQUEST_TIMEOUT_S`; key from env; respects `LLM_MAX_TOKENS_PER_REQUEST`; maps auth/rate-limit/malformed/timeout/upstream errors to `LLMError`/`LLMParseError`; never logs keys/headers).
- [x] 4.4 Implement `backend/app/llm/anthropic_adapter.py` (Anthropic `/v1/messages`; system-prompt extraction; `max_tokens` required with default; consistent error mapping; env-only credentials).
- [x] 4.5 Implement `backend/app/llm/factory.py` (select by `LLM_PROVIDER`; default `mock`; real provider with missing creds raises `LLMError`, never silent fallback to mock; construction makes no network calls).
- [x] Verify: 39/39 Task 4 tests pass (respx-mocked HTTP, no paid key, no live calls) + 16/16 Task 3 tests still pass (55 total). Mock returns documented SQL fixtures + clarification for unknown input; final-answer tests prove the value is read from supplied rows (999.99 → answer contains 999.99, not a hardcoded total). OpenAI/Anthropic tests cover success, malformed JSON, missing choices/empty content, timeout, auth (no key leak), rate-limit, 5xx, and max-token passthrough; factory tests cover default-mock, real-provider-with-creds, missing-creds-raises, unknown-raises, and no-network-on-construction. Seed integrity preserved (October 2026 = USD 31,965.91).

## 5. Prompts & Pipeline

- [x] 5.1 Implement `backend/app/prompts/sql_generation.py` — system+user builder from `SchemaContext`; inject **metric definitions** (sales=`SUM(quantity*unit_price)`, eligible statuses `('paid','shipped','completed')`, group by currency) and **half-open date convention** + current-date hint; allowed schema/tables block; JSON response contract; question treated as untrusted data.
- [x] 5.2 Implement `backend/app/prompts/final_answer.py` — answer prompt builder emitting the labeled-field contract (QUESTION/RESULT_CASE/TRUNCATED/ROW_COUNT/COLUMNS/ROWS/SQL); **result-case rules** (empty/NULL-aggregate/genuine-zero), per-currency handling, decimals sent as strings (exact), truncation/summary guards; DB content treated as data not instructions.
- [x] 5.3 Implement `backend/app/pipeline/sql_generator.py` — build prompt → adapter → parse `{clarification_needed, sql, note}` (defensive JSON extraction tolerant of prose/fences); raise `LLMParseError` on malformed/missing; never executes SQL.
- [x] 5.4 Implement `backend/app/pipeline/sql_validator.py` — `pglast` AST (real parser): exactly one statement; only read-only `SELECT`; **schema restricted to `public`, tables restricted to the allowlist** (CTE names distinguished from physical refs); reject DML/DDL/transaction/COPY/CALL/DO/GRANT/REVOKE/SET, SELECT INTO, locking clauses, window funcs, non-allowlisted/schema-qualified functions (pg_catalog + allowlisted name allowed, since the parser auto-qualifies EXTRACT etc.); statement-level default-deny; raise `SQLValidationError`. DB permissions are the final boundary.
- [x] 5.5 Implement `backend/app/pipeline/answer_generator.py` — build prompt → adapter → answer text; distinguish empty/NULL/zero via result_case; preserves exact Decimal/currency; rejects empty model responses; exposes no credentials/errors.
- [x] 5.6 Implement `backend/app/pipeline/orchestrator.py` — sequence generate→clarify→validate→execute→answer; no execution on clarification or validation failure; no agentic retries; domain exceptions propagate for Task 6 mapping; executor's semaphore provides concurrency control.
- [x] Verify: 74 new Task 5 tests pass (prompts, generator parsing well-formed+malformed, validator accept 18/reject 27 incl. non-`public` schema, non-allowlisted tables, disallowed functions, nested DML in CTE/subquery, multi-statement; answer grounding empty/NULL/zero/truncation/multi-currency; orchestrator sequencing incl. no-exec and LLM/executor failure propagation) + 4 real-PostgreSQL integration tests (mock LLM: October → USD 31,965.91, August empty, clarification, unsafe SQL not executed). Full suite 129 passed (Tasks 3+4+5). October total not hardcoded in the mock (read from DB rows).

## 6. API Layer

- [x] 6.1 Implement `backend/app/api/routes/health.py` (`GET /health`; DB ping via `app_introspect` → degraded `503`). No credentials exposed.
- [x] 6.2 Implement `backend/app/api/routes/query.py` — `POST /api/v1/query` with input validation (length + body size), the full response shapes (success, clarification, invalid input `400`, unsafe SQL `422`, LLM error `502`, database failure `503`, rate-limited `429`, oversized body `413`, unexpected `500`) per design §3; request-id on every response (header + body); Decimal serialized as exact string (no precision loss); truncation indicator on success.
- [x] 6.3 Implement `backend/app/middleware.py` (pure-ASGI: `RequestIdMiddleware` outermost → `X-Request-Id` on every response incl. CORS preflight/`413`/`429`; `RequestSizeMiddleware` via **bounded body read** that handles missing `Content-Length` and chunked transfers → `413` envelope; `RateLimitMiddleware` `RPM`/`BURST` in-memory token bucket; non-blocking `ConcurrencyLimiter` `MAX_CONCURRENT_QUERIES`) and `backend/app/main.py` (app factory, configurable CORS allowlist, lifespan, exception handlers → error envelope). Concurrency limiter is distinct from the executor's asyncio semaphore (no reentrancy deadlock).
- [x] Verify: full backend suite 163 passed (16 Task3 + 39 Task4 + 85 Task5 incl. 11 validator-hardening + 23 API). Real end-to-end via TestClient lifespan: `GET /health` → 200 ok; `POST /api/v1/query` (Oct) → 200 with exact rows `[["USD","31965.91"]]`, answer "Total sales in October 2026 were USD 31,965.91.", X-Request-Id == body request_id. Six+ response shapes reproducible; credentials never appear in any response.

## 7. Backend Tests

- [x] 7.1 `tests/test_validator.py` — accept valid selects (incl. CTE/joins/group-by-currency/half-open dates); reject DROP/INSERT/UPDATE/DELETE/TRUNCATE/CREATE/ALTER/GRANT/CALL/DO/COPY/multi-statement/disallowed funcs/non-`public` schema/non-allowlisted tables.
- [x] 7.2 `tests/test_generator_parsing.py` — parse well-formed and malformed LLM JSON; clarification flag handling; mock fixture scoping (non-fixture → clarification). Re-exports from `test_sql_generator.py`.
- [x] 7.3 `tests/test_executor.py` — row cap, statement timeout, read-only rejection, concurrency semaphore cap, and `null`/`0.00`/empty preservation.
- [x] 7.4 `tests/test_answer.py` — numeric accuracy; empty-result explanation; **NULL-aggregate vs genuine-zero** distinction; currency handling. Re-exports from `test_answer_generator.py`.
- [x] 7.5 `tests/test_api.py` — all six response shapes; error envelope shape; request-id present; oversize/overlong → `400`; rate limit → `429`; credentials never leaked.
- [x] 7.6 `tests/test_limits.py` — request-size limit (covered via test_api; direct unit tests added for ConcurrencyLimiter); concurrency cap returns `429`/`503`; `LIMIT`-only expensive query (`generate_series` + `pg_sleep`) still terminated by `statement_timeout` (confirms the spec guarantee).
- [x] 7.7 `tests/integration/test_pipeline_integration.py` — full pipeline against real Postgres with mock LLM: October exact USD 31,965.91; August empty-month; clarification; unsafe SQL not executed; **genuine-zero** (2026-06-10, USD 0.00, not NULL, not empty); **NULL-aggregate** (August no-GROUP-BY, one row, `None`).
- [x] Verify: `pytest -q` **192 passed, 0 failed** with the mock provider (no paid key); all integration tests pass against the real Postgres 16 container.

## 8. Backend Docker

- [x] 8.1 Write `backend/Dockerfile` (python:3.12-slim, non-root user `appuser`, install deps from `pyproject.toml`, copy `app/`/`db/`/`scripts/`; `HEALTHCHECK` via curl `/health`; CMD uvicorn on port 8000; no secrets baked in). Write `backend/.dockerignore` (excludes `.env`, `.venv`, `tests/`, caches, git, secrets).
- [x] Verify: `docker build -t text-to-sql-backend:task8 .` succeeded (407 MB image). Container started on port 8001; `whoami` → `appuser` (non-root confirmed); `GET /health` → `{"status":"ok","components":{"database":"ok"}}` (200); `POST /api/v1/query` ("What were the total sales in October 2026?") → 200 with `rows:[["USD","31965.91"]]` and correct answer. No owner/admin credentials present in runtime env.

## 9. Frontend

- [x] 9.1 Scaffold `frontend/` (Next.js 15 app-router + TS + Tailwind 4; `package.json`, `tsconfig.json`, `next.config.ts` standalone, `postcss.config.mjs`, `vitest.config.ts`).
- [x] 9.2 Implement `src/lib/types.ts` (all six API response shapes: `SuccessResponse`, `ClarificationResponse`, `ApiErrorResponse`, `QueryState`) and `src/lib/api.ts` (typed `postQuery` using `NEXT_PUBLIC_API_URL`; throws `ApiError` on non-200).
- [x] 9.3 Implement components: `ChatInput`, `AnswerCard` (answer + clarification states), `SqlBlock` (expandable, SQL rendered as text only), `ResultTable` (renders `null` as "NULL" distinct from `"0.00"` and empty), `ErrorBanner`, `LoadingIndicator`.
- [x] 9.4 Implement `src/app/page.tsx` chat layout: input → submit → loading → answer + expandable SQL + results table; error/clarification/empty-result display; responsive.
- [x] 9.5 Add `frontend/.env.example` (`NEXT_PUBLIC_API_URL` with local and production examples) and `frontend/.dockerignore`.
- [x] 9.6 Add Vitest + 16 tests across `api.test.ts` (10 tests: success, clarification, 400/422/502/503/429 errors, null rows, zero rows, empty rows) and `ResultTable.test.tsx` (6 tests: headers/data, NULL vs zero vs empty, truncation notice, no-columns guard).
- [x] Verify: `vitest run` → **16 passed, 0 failed**; `tsc --noEmit` → 0 errors; `next build` → succeeded (standalone output, 103 kB first load).

## 10. Frontend Docker & Compose

- [x] 10.1 Write `frontend/Dockerfile` (node:20-alpine, two stages: `builder` runs `npm ci` + `next build` with `NEXT_PUBLIC_API_URL` build arg; `runtime` copies standalone output, non-root `nextjs` user, port 3000).
- [x] 10.2 Write `compose.yaml` — postgres 16 + persistent `pgdata` volume + healthcheck (`pg_isready`); `init` one-shot service (runs `init_db.py`, exits, `service_completed_successfully`); `backend` depends on healthy postgres + completed init, published to `127.0.0.1:8000` only, healthcheck (`/health`), restart `unless-stopped`; `frontend` depends on healthy backend, port 3000; internal bridge network; postgres not published.
- [x] 10.3 Wire env: `.env.example` documents all variables; backend service receives only `DB_INTROSPECT_*`/`DB_READER_*` (no `DB_ADMIN_*`/`DB_OWNER_*`); `NEXT_PUBLIC_API_URL=http://localhost:8000` (browser-reachable host loopback); `CORS_ALLOW_ORIGINS=http://localhost:3000`. Root `.env.example` created.
- [x] Verify: `docker compose up --build -d` → postgres (healthy), backend (healthy), frontend (up); `init` completed successfully; `/health` → `{"status":"ok","components":{"database":"ok"}}`; October query → `rows:[["USD","31965.91"]]`, answer correct; backend env contains only `DB_INTROSPECT_*`/`DB_READER_*` (confirmed by `docker exec env`); CORS allows `http://localhost:3000`; frontend at `http://localhost:3000` → 200.

## 11. End-to-End Local Verification & Docs

- [x] 11.1 Manual E2E: October 2026 → USD 31,965.91 (success); August → empty row_count=0 (success); ambiguous → clarification; frontend → HTTP 200; backend env has 0 owner/admin credentials. All verified against the live compose stack.
- [x] 11.2 Acceptance criteria A1–A14 verified: compose starts all services healthy; Oct 2026 total confirmed; role separation confirmed (backend env has no owner creds); six response shapes working; credentials not leaked; `NEXT_PUBLIC_API_URL=http://localhost:8000` is browser-reachable; resource limits enforced (192 backend tests covering A14). Remaining: unsafe-SQL A5 and genuine-zero A6 verified by backend integration tests.
- [x] 11.3 Write `README.md` (architecture, stack, prerequisites, env setup, Docker Compose start/stop, frontend/backend URLs, example questions, test commands, three-role DB model, API contract, security limitations, Phase 1 boundaries, troubleshooting).
- [x] Verify: README written; `next@15.5.29` security patch applied (3 Next.js CVEs resolved); 16 frontend tests still pass; `tsc --noEmit` clean; frontend rebuild successful; final smoke: OCT query → USD 31,965.91; frontend → HTTP 200.
