# Requirements: Production-Ready Text-to-SQL AI System (Phase 1)

## 1. Overview

Build a production-oriented web application that lets users ask natural-language questions about a PostgreSQL e-commerce database and receive grounded, accurate answers. The system translates questions into PostgreSQL `SELECT` statements via an LLM, validates them with a PostgreSQL-aware AST validator, executes them against a restricted read-only database role, and generates a concise natural-language answer from the actual returned rows.

This is Phase 1: the core Text-to-SQL pipeline end-to-end, Dockerized for local development. Phases 2–5 (visualization, embeddings/few-shot, clarification, agentic self-correction) are explicitly out of scope.

## 2. Goals

- Accept a natural-language question and return an answer grounded in real database results.
- Never fabricate query results.
- Enforce SQL safety with a PostgreSQL-aware AST validator **and** database-level read-only permissions as the final security boundary (defense in depth).
- Separate database initialization credentials from runtime credentials: the running application never requires the owner or superuser role.
- Keep the codebase modular so Phases 2–5 can be added without major rewrites.
- Run fully locally via Docker Compose with no paid infrastructure.
- Make frontend and backend independently deployable (Vercel + AWS EC2 later).

## 3. Confirmed Stack

- Frontend: Next.js + TypeScript + Tailwind CSS
- Backend: Python 3.12 + FastAPI + Pydantic + SQLAlchemy
- Database: PostgreSQL 16
- Development: Docker + Docker Compose + Git + GitHub
- Workflow: Kiro spec-driven development
- Future deployment: Vercel (frontend); AWS EC2 with Docker Compose + PostgreSQL on the same instance + Caddy HTTPS (backend + database)

This stack is fixed for Phase 1 and is not subject to substitution.

## 4. Non-Goals (Phase 1)

- No charts, chart-ready data prompts, or visualization (Phase 2).
- No embeddings, vector DB, or dynamic few-shot retrieval (Phase 3).
- No ambiguous-resolution / categorical-matching / clarification *dialogue* (Phase 4). The system may only *decline* an uninterpretable question with a single clarification message, not hold a conversation.
- No agentic SQL error correction, retry loops, or self-evaluation (Phase 5).
- No provisioning of AWS, Vercel, Caddy, or production secrets.
- No multi-tenant auth, user accounts, or streaming responses.
- No claim that the mock LLM provider handles arbitrary natural-language questions. The mock handles only a documented fixture set.

## 5. Critical Decisions (assumed defaults — correct if needed)

These are the consequential choices made up front. Each is reversible but should be confirmed:

1. **Three database roles, separated by lifecycle.** `app_owner` (DDL + seed, used *only* by the init/migration script), `app_introspect` (least-privilege catalog reader for schema context at runtime), `app_reader` (executes untrusted SQL, read-only). The FastAPI app loads only `app_introspect` and `app_reader` connection configs; the owner/superuser credentials are never imported into the app runtime and live in a separate env namespace used solely by `init_db.py`.
2. **Default LLM provider**: an OpenAI-compatible HTTP API (works with OpenAI and local OpenAI-compatible servers such as LM Studio / Ollama). Anthropic is also implemented. A **mock** provider is the default when no key is present and is used by all tests. Credentials live in env vars only.
3. **SQL validator**: `pglast` (wraps the real PostgreSQL parser, `libpg_query`) producing a true AST. We walk the AST to enforce read-only rules, restrict allowed schemas/tables, and reject unsafe functions/constructs — not regex, not prompt-only. **Database permissions remain the final security boundary**: even if the validator is bypassed, the read-only role and `READ ONLY` transaction prevent any mutation.
4. **SQL execution driver**: `asyncpg` for the read-only executor (fast, pure async, supports `SET LOCAL statement_timeout` and `BEGIN READ ONLY`). SQLAlchemy is used only for config/introspection convenience, never to run untrusted SQL.
5. **Schema context**: built at runtime from catalog introspection (via `app_introspect`) and cached in-memory with TTL; not hardcoded, so future migrations stay correct.
6. **Runtime versions**: Python 3.12, Node 20 LTS, PostgreSQL 16.
7. **Defaults (env-configurable)**: `QUERY_ROW_LIMIT=1000`, `QUERY_STATEMENT_TIMEOUT_MS=10000`, `LLM_REQUEST_TIMEOUT_S=30`, `MAX_CONCURRENT_QUERIES=10`, `RATE_LIMIT_RPM=60`, `RATE_LIMIT_BURST=10`, `MAX_REQUEST_BYTES=8192`, `MAX_QUESTION_LENGTH=1000`.
8. **Resource caps, not just row caps**: a row `LIMIT`/`FETCH` cap does **not** prevent expensive server-side work (sorts, hashes, cross joins run before the limit is applied). The authoritative resource cap is `statement_timeout`; row limits and the read-only role's lack of expensive/administrative privileges are secondary controls.
9. **Testing**: `pytest` (+ `pytest-asyncio`) for backend; `Vitest` for frontend. Integration tests run against the real Postgres container; unit tests use the mock provider. Tests use only documented mock fixtures.
10. **CORS**: browser calls backend directly (no Next.js server-side proxy), keeping the two deployables independent; allowlist is env-configurable per environment.
11. **Currency units**: explicit `currency` column on `orders` (default `'USD'`); the answer references currency only when present in the result; we never assume "USD".

## 6. Domain Conventions

### 6.1 Metric Definitions
- **"sales" / "total sales" / "revenue"** for a period = `SUM(order_items.quantity * order_items.unit_price)` over `order_items` joined to `orders`.
- **Eligible order statuses**: `('paid', 'shipped', 'completed')`. Exclude `pending` (not yet committed) and `cancelled` (voided). Every "sales" query filters `orders.status IN ('paid','shipped','completed')`.
- **Currency grouping**: because `currency` lives on `orders`, a total-sales query groups results by currency (`GROUP BY o.currency`) so different currencies are never summed together. With a single currency this collapses to one row.
- The SQL-generation prompt is given these definitions verbatim so the LLM does not invent its own metric.

### 6.2 Date Filtering (half-open intervals)
- All date ranges use **inclusive start, exclusive end**: `order_date >= 'YYYY-MM-DD' AND order_date < 'YYYY-MM-DD'`.
- "October 2026" → `order_date >= '2026-10-01' AND order_date < '2026-11-01'`.
- "This month"/"last month" resolve from a current-date hint supplied to the prompt (the system date at request time). The LLM must not assume a specific "today" without the hint.

### 6.3 Result Semantics (three distinct cases)
The system and tests must distinguish:
1. **Empty result set** — zero rows returned (e.g., no orders in the range). Answer explains the absence: "No qualifying orders were found for October 2026." Never reports a number.
2. **NULL aggregate** — e.g., `SUM(...)` over zero matching rows returns SQL `NULL`, not `0`. The rows array contains one row with a `null` value. Answer states absence of data, not zero: "There were no qualifying sales in that period." The API preserves `null` in `rows` distinct from the number `0`.
3. **Genuine numeric zero** — `SUM(...)` of matching rows that legitimately total `0.00`. The rows array contains `0.00`. Answer reports the zero and notes qualifying rows existed. (Rare but documented and tested.)

These three must be distinguishable in the returned `rows`/`row_count` and in the generated answer. Tests cover all three.

## 7. Functional Requirements

### FR-1 — Database, Roles & Sample Data
- A PostgreSQL database `ecom` with tables `customers`, `products`, `orders`, `order_items` (schema in design §4).
- Proper PKs, FKs, data types, check constraints, and relationships.
- Realistic synthetic records across multiple months, **including October 2026**, so "total sales in October 2026" is answerable with a reproducible total.
- **Three roles** (see design §5): `app_owner` (DDL+seed only), `app_introspect` (catalog `SELECT` only), `app_reader` (read-only table `SELECT` only). The running app never needs `app_owner` or superuser credentials.
- `app_reader` and `app_introspect` cannot `INSERT/UPDATE/DELETE/TRUNCATE`, cannot `CREATE/DROP/ALTER`, and cannot access administrative functions or tables beyond catalog reads.
- Initialization and seeding run as `app_owner` via `init_db.py`; idempotent.

### FR-2 — SQL Generation
- A version-controlled SQL-generation prompt takes: the user question, the PostgreSQL schema (tables, columns, types, relationships), the **metric definitions** (sales, eligible statuses, currency grouping), the **date-filter convention** (half-open), the current-date hint, and dialect notes. It returns a structured response with the SQL plus an optional clarification flag.
- Generated SQL must be PostgreSQL-compatible, use only existing tables/columns in the `public` schema, respect FK relationships, support joins/aggregation/filtering/grouping/ordering, group totals by currency, and never mutate data or perform administrative actions.
- If the question cannot be interpreted reliably (ambiguous term, undefined business concept, unspecified date range the schema/conventions cannot disambiguate), the system returns a clarification request instead of guessing.

### FR-3 — SQL Validation & Execution
- Every generated statement is validated by a PostgreSQL-aware AST validator before execution.
- The validator enforces: **exactly one** top-level statement; only a read-only `SELECT` (incl. `WITH` CTEs and `JOIN`s that resolve to reads); references only to the allowed schema (`public`) and allowed tables; no disallowed functions/constructs. Rejected: multiple statements, DML, DDL, transaction control, `COPY`, `CALL`, `DO`, `GRANT/REVOKE`, unsafe functions, and any node outside the allowlist.
- **Database permissions are the final security boundary.** Execution uses `app_reader` inside a `READ ONLY` transaction, so even a bypassed validator cannot mutate data.
- Resource limits: `SET LOCAL statement_timeout` (the authoritative cap), row-limit `FETCH` cap (secondary), and **application-level concurrency control** (a bounded semaphore limiting concurrent query executions). A row cap alone is explicitly *not* relied upon to prevent expensive execution.
- Database credentials and raw internal errors are never surfaced to the client.

### FR-4 — Final Answer Generation
- A separate answer prompt takes: the original question, executed SQL, actual rows, and column metadata, and returns a concise natural-language answer.
- The answer uses only returned data, **distinguishes empty result sets, NULL aggregates, and genuine zeros** (§6.3), preserves numeric accuracy, references currency only when a `currency` column is present in the result, and separates facts from interpretation.

### FR-5 — Backend API
- `POST /api/v1/query` accepting `{"question": "..."}` and returning **exactly one** of six structured response shapes (see design §3): success, clarification, invalid input, unsafe SQL, LLM error, database failure.
- `GET /health` reporting service and DB connectivity.
- Appropriate HTTP status codes, a consistent structured error envelope, and a request-id on every response.

### FR-6 — Frontend
- A minimal professional chat-style UI: question input, submit, loading state, natural-language answer, expandable generated-SQL section, tabular results, clear errors, responsive layout. No charts.

### FR-7 — Docker & Networking
- `compose.yaml` with frontend, backend, postgres, persistent volume, health checks, restart policies, internal networking. Postgres never published publicly. `.dockerignore` and `.env.example` provided.
- **Local mode**: the backend publishes its port to **localhost only** (loopback, `127.0.0.1`) so the user's browser can reach it; `NEXT_PUBLIC_API_URL=http://localhost:<port>`. Postgres is not published to the host.
- **Production mode (future)**: the browser calls the backend over HTTPS via Caddy on EC2; `NEXT_PUBLIC_API_URL=https://api.<domain>`. CORS allows only the Vercel origin.
- `NEXT_PUBLIC_API_URL` is always a browser-reachable URL; the frontend never performs server-to-backend calls in Phase 1.

### FR-8 — Testing
- Automated tests for: SQL-generation response parsing, validation, rejection of unsafe queries, execution, answer formatting (incl. empty/NULL/zero), API response validation for all six response shapes, invalid questions, LLM failures, DB failures. Mock-based tests must not require a paid LLM and must use only documented mock fixtures. Integration tests exercise the real Postgres pipeline with the mock provider.

## 8. Non-Functional Requirements

### NFR-1 Security
- No hardcoded credentials or connection strings. Secrets only via env.
- **Credential separation**: the app never loads owner/superuser credentials; only `app_introspect` and `app_reader` connection configs exist in app settings.
- Defense in depth: AST validation **and** three least-privilege roles **and** read-only transaction **and** `statement_timeout` **and** row cap. DB permissions are the final boundary.
- No SQL is executed without passing AST validation; no SQL is executed as a privileged role.
- Errors to clients are generic; details go to structured logs only.
- CORS allowlist is env-configurable.

### NFR-2 Resource Limits & Concurrency (future-public-deployment-ready)
- **Request-size limit**: reject bodies above `MAX_REQUEST_BYTES`; questions above `MAX_QUESTION_LENGTH` are `400 invalid_question`.
- **Rate limiting**: in-memory token-bucket per client IP for Phase 1 (configurable RPM/burst); designed to swap for Redis-backed limiting later. Over-limit → `429`.
- **Concurrency protection**: a bounded semaphore limits concurrent query-pipeline executions to `MAX_CONCURRENT_QUERIES`; excess requests get `429`/`503` and are not queued indefinitely.
- **LLM usage limits (configurable, future enforcement)**: `LLM_MAX_TOKENS_PER_REQUEST`, `LLM_MAX_REQUESTS_PER_MINUTE`, `LLM_MONTHLY_CAP`. Config keys exist now; full metering/accounting is a future-deployment concern, not built in Phase 1.
- `statement_timeout` is the authoritative per-query resource cap; row limits and role privileges are secondary.

### NFR-3 Reliability & Operations
- Structured JSON logging (level, timestamp, request id, component).
- Health checks for backend and DB; compose restart policies.
- Idempotent DB init/seed (safe to re-run).

### NFR-4 Performance & Footprint
- Lightweight enough for a small VM (single FastAPI process, single Postgres, single Next.js app).
- Schema context cached, not re-introspected per request.
- Concurrency caps prevent a single noisy query set from exhausting the instance.

### NFR-5 Maintainability & Future-Proofing
- Provider-agnostic LLM adapter behind an interface; adding a provider = one new class.
- Prompts are version-controlled modules, not inline strings.
- Pipeline stages (generate → validate → execute → answer) are independently testable.
- Config via a single settings object; no scattered `os.getenv`.

### NFR-6 Mock Provider
- The mock LLM adapter maps a **documented, finite set of fixture questions** to fixed, deterministic responses and otherwise returns a deterministic clarification ("The mock provider only supports documented fixture questions."). The fixture set is specified in design §9. Tests use only fixtures; no test asserts that arbitrary natural-language questions succeed against the mock.

## 9. Testable Acceptance Criteria

A1. `docker compose up` starts postgres, backend, frontend; all report healthy; no paid API key required for the stack to start.

A2. Seeded data contains October 2026 orders; catalog introspection via `app_introspect` confirms tables/columns/FKs exist.

A3. **Role separation**: `app_reader` and `app_introspect` cannot `INSERT/UPDATE/DELETE/DROP` (each errors with a permission denial, verified by tests); the running app starts and serves `/health` without `app_owner`/superuser credentials being available to it.

A4. `POST /api/v1/query` with the documented fixture question `"What were the total sales in October 2026?"` returns 200 `status:"success"`, a valid PostgreSQL `SELECT` that filters `status IN ('paid','shipped','completed')` and groups by currency, and an `answer` whose per-currency totals match the DB sum exactly.

A5. The validator rejects each of: multiple statements, `DROP TABLE`, `INSERT`, `UPDATE`, `DELETE`, `TRUNCATE`, `CREATE`, `ALTER`, `GRANT`, `CALL`, `DO`, `COPY`, references to non-`public` schemas or non-allowlisted tables, and disallowed functions — before any DB call (verified by tests; none reach the executor).

A6. **Result-semantics tests** pass for all three cases: empty result set (answer explains absence), NULL aggregate (answer states absence, not zero; `rows` contains `null`), and genuine zero (answer reports `0.00` and that qualifying rows existed).

A7. An uninterpretable/ambiguous question returns a structured clarification response (`status:"clarification"`), not a fabricated answer.

A8. When the LLM API fails or times out, the API returns `502` with the `llm_error` envelope and never crashes.

A9. When the DB is unreachable, `GET /health` reports degraded (`503`) and `POST /api/v1/query` returns `503` with the `database_unavailable` envelope.

A10. **Six response shapes verified**: success, clarification, invalid input (`400`), unsafe SQL (`422`), LLM error (`502`), database failure (`503`) each return their exact documented envelope shape (design §3).

A11. All backend unit tests pass with the mock LLM provider using only documented fixtures; integration tests pass against the real Postgres container with the mock provider. Frontend unit tests pass via `vitest run`.

A12. Backend never returns raw DB credentials, internal stack traces, or connection strings in any response.

A13. CORS reflects the configured allowlist; a disallowed origin is rejected. `NEXT_PUBLIC_API_URL` is a browser-reachable URL in both local and (documented) production networking modes.

A14. **Resource limits**: a request body over `MAX_REQUEST_BYTES` or a question over `MAX_QUESTION_LENGTH` returns `400`; concurrent requests exceeding `MAX_CONCURRENT_QUERIES` return `429`/`503` rather than exhausting the process; a slow query exceeding `statement_timeout` returns `502 query_execution_failed` (generic message). A `LIMIT`-only query that would do expensive work is still bounded by `statement_timeout` (demonstrated by a test).
