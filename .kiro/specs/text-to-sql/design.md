# Design: Production-Ready Text-to-SQL AI System (Phase 1)

## 1. System Architecture

```mermaid
flowchart LR
  Browser["Browser (Next.js chat UI)"] -->|"POST /api/v1/query (browser-reachable URL)"| Backend["FastAPI Backend"]
  Backend --> RL["Rate limit + request-size + concurrency guard"]
  RL --> Gen["SQL Generator (LLM adapter)"]
  Gen --> Val["SQL Validator (pglast AST)"]
  Val --> Sem["Concurrency semaphore"]
  Sem --> Exe["Read-only Executor (asyncpg)"]
  Exe --> DB[("PostgreSQL ecom (app_reader, READ ONLY txn)")]
  Backend --> Ans["Answer Generator (LLM adapter)"]
  Ans --> Browser
  Backend -.->|"catalog introspection (app_introspect, cached)"| DB
  Init["init_db.py (app_owner only, not in app runtime)"] -.->|"schema + seed + roles"| DB
```

Two independently deployable units:
- **Frontend** — Next.js (TypeScript, Tailwind). Client chat UI; calls backend directly from the browser over HTTP with CORS. Never calls the backend server-to-server in Phase 1.
- **Backend** — FastAPI app exposing the Text-to-SQL pipeline and `/health`.

### Credential separation (critical)
The application runtime uses exactly two database roles — `app_introspect` (catalog reads) and `app_reader` (untrusted SQL). `app_owner`/superuser credentials exist only in the init/migration path (`init_db.py`) and are **not** present in the app's settings or process environment at runtime. The app must start and serve traffic without any owner/superuser credential available.

### High-level request flow
1. Client `POST /api/v1/query { question }` to a browser-reachable backend URL.
2. Middleware (outermost-first): request-id assignment, CORS, rate-limit, **bounded request-body enforcement** (rejects bodies exceeding `MAX_REQUEST_BYTES` whether or not `Content-Length` is present — incl. chunked/missing-length transfers — with `413`). Request-id is outermost so every response, including CORS preflight and `413`/`429`, carries `X-Request-Id`.
3. Orchestrator acquires the pipeline concurrency semaphore (else `429`/`503`).
4. SQL Generator builds the prompt from cached `SchemaContext` + metric/date conventions + question; calls the LLM adapter.
5. If the LLM signals clarification needed → return `clarification` response (no SQL executed).
6. Validator parses SQL with `pglast`; enforces single read-only `SELECT`, allowed schema/tables, allowed functions; raises `SQLValidationError` on violation (no DB call).
7. Executor opens a connection as `app_reader`, `BEGIN READ ONLY`, `SET LOCAL statement_timeout`, runs the query with a `FETCH` cap, returns rows + column metadata + row_count.
8. Answer Generator receives question + SQL + rows + columns; distinguishes empty/NULL/zero; returns prose.
9. API assembles the documented response and returns it. Exceptions map to the error envelope (§9).

## 2. Component Responsibilities

### Backend modules (`backend/app`)
- `main.py` — FastAPI app factory: request-size + CORS + rate-limit middleware, request-id, concurrency semaphore, routers, lifespan (pool + schema-context warmup), exception handlers → error envelope.
- `config.py` — Pydantic Settings; single source of truth for env. Exposes `app_introspect` + `app_reader` connection configs, limits, timeouts, LLM config, CORS, rate-limit, concurrency. **Does not** expose owner/superuser connection config.
- `core/logging.py` — structured JSON logging; request-id context.
- `core/errors.py` — typed domain exceptions + API error envelope mapping.
- `middleware.py` (`backend/app/middleware.py`) — pure-ASGI middlewares: `RequestIdMiddleware` (outermost; writes `scope["state"]["request_id"]` and appends `X-Request-Id` to every response, including CORS preflight, `413`, and `429`); `RateLimitMiddleware` (per-IP in-memory token bucket → `429`; process-local, swap for Redis in production); `RequestSizeMiddleware` (bounds the actual body via a bounded read — handles missing `Content-Length` **and** chunked transfers, not just the header; oversized → `413` with standard error envelope + request id); `ConcurrencyLimiter` (non-blocking counter, distinct from the executor's asyncio semaphore).
- `db/schema.py` — catalog introspection via `app_introspect` → `SchemaContext` (tables, columns w/ types, FKs). Cached with TTL.
- `db/connections.py` — two async pools at runtime: `introspect` and `readonly`. Built from config. No owner pool in the app.
- `db/executor.py` — read-only transaction execution: `BEGIN READ ONLY`, `SET LOCAL statement_timeout`, `FETCH` cap, **acquires a concurrency semaphore** around execution. Maps DB errors to generic messages. Preserves `NULL` vs `0` vs empty.
- `llm/base.py` — `LLMAdapter` Protocol: `generate(messages, ...) -> LLMResponse`.
- `llm/` adapters — `OpenAICompatibleAdapter`, `AnthropicAdapter`, `MockLLMAdapter`; `factory.py` selects by `LLM_PROVIDER` (default `mock` if no key).
- `prompts/sql_generation.py` / `prompts/final_answer.py` — versioned prompt builders. Inject metric definitions, date convention, and current-date hint. Return message lists; do not call the LLM.
- `pipeline/sql_generator.py` — builds prompt from `SchemaContext`, calls adapter, parses structured response (SQL + clarification flag); raises `LLMParseError` on malformed output.
- `pipeline/sql_validator.py` — `pglast` AST walker; schema/allowtable + node/function allowlist; raises `SQLValidationError` with reason.
- `pipeline/answer_generator.py` — builds answer prompt from results, calls adapter, returns prose; distinguishes empty/NULL/zero.
- `pipeline/orchestrator.py` — sequences generate → clarify → validate → execute → answer; enforces concurrency semaphore; maps exceptions to status codes.
- `api/routes/query.py` — `POST /api/v1/query` (input validation, size/length limits, six response shapes).
- `api/routes/health.py` — `GET /health` (liveness) + `GET /health/ready` (DB ping via `app_introspect`).

### Database scripts (`backend/db`, `backend/scripts`)
- `db/schema.sql` — DDL for `ecom` (tables, PKs, FKs, indexes, check constraints).
- `db/seed.sql` — deterministic synthetic data incl. October 2026; reproducible totals.
- `db/roles.sql` — create `app_owner`, `app_introspect`, `app_reader` with grants/revokes per §5.
- `scripts/init_db.py` — idempotent: connect as superuser/owner, create DB + roles, run schema + seed as `app_owner`. Uses owner/superuser env vars in a **separate namespace** (`DB_OWNER_*`) not read by the app. Safe to re-run.

### Frontend (`frontend`)
- `src/app/page.tsx` — chat page (client component).
- `src/components/` — `ChatInput`, `AnswerCard`, `SqlBlock` (expandable), `ResultTable`, `ErrorBanner`, `LoadingIndicator`.
- `src/lib/api.ts` — typed client calling `${NEXT_PUBLIC_API_URL}/api/v1/query` (browser-reachable URL).
- `src/lib/types.ts` — shared response/error types mirroring backend contract.

## 3. API Contracts

`NEXT_PUBLIC_API_URL` is always browser-reachable; `api.ts` uses it directly. The frontend never makes server-side backend calls.

### `POST /api/v1/query`
Request (size-capped at `MAX_REQUEST_BYTES`; question ≤ `MAX_QUESTION_LENGTH`):
```json
{ "question": "What were the total sales in October 2026?" }
```

**Six response shapes:**

1. Success — `200`:
```json
{
  "question": "What were the total sales in October 2026?",
  "sql": "SELECT o.currency, SUM(oi.quantity * oi.unit_price) AS total_sales FROM order_items oi JOIN orders o ON oi.order_id = o.order_id WHERE o.status IN ('paid','shipped','completed') AND o.order_date >= '2026-10-01' AND o.order_date < '2026-11-01' GROUP BY o.currency",
  "columns": ["currency","total_sales"],
  "rows": [["USD", 42318.50]],
  "row_count": 1,
  "answer": "In October 2026, qualifying sales (orders paid, shipped, or completed) totaled USD 42,318.50.",
  "status": "success"
}
```

2. Clarification — `200` (uninterpretable question):
```json
{
  "question": "show me the thing",
  "sql": null,
  "columns": [],
  "rows": [],
  "row_count": 0,
  "answer": null,
  "status": "clarification",
  "clarification": "I can't interpret 'the thing'. Could you specify the metric (e.g., total sales) and time period?"
}
```

3. Invalid input — `400`:
```json
{ "error": { "code": "invalid_question", "message": "The question is missing, too long, or the request body is too large.", "request_id": "..." } }
```

4. Unsafe SQL — `422` (validator rejected; SQL never reached the DB):
```json
{ "error": { "code": "sql_validation_failed", "message": "The generated query is not allowed.", "request_id": "..." } }
```

5. LLM error — `502` (LLM call failed, timed out, or returned unparseable output):
```json
{ "error": { "code": "llm_error", "message": "The AI service could not produce a query. Please retry.", "request_id": "..." } }
```

6. Database failure — `503` (DB unreachable) / query execution failure — `502` (DB-side error incl. statement timeout):
```json
{ "error": { "code": "database_unavailable", "message": "The database is temporarily unavailable.", "request_id": "..." } }
```
```json
{ "error": { "code": "query_execution_failed", "message": "The query could not be completed.", "request_id": "..." } }
```
Rate/concurrency limit — `429`:
```json
{ "error": { "code": "rate_limited", "message": "Too many requests. Please retry shortly.", "request_id": "..." } }
```
Unhandled — `500` with `code:"internal_error"`. Every response carries a `request_id` (header + body).

### `GET /health`
```json
{ "status": "ok", "components": { "database": "ok" } }
```
Degraded (DB down): `503` `{ "status":"degraded", "components":{"database":"down"} }`.

### Response semantics for rows
- Empty result set: `rows: []`, `row_count: 0`.
- NULL aggregate: `rows: [["USD", null]]`, `row_count: 1` (NULL preserved, not coerced to 0).
- Genuine zero: `rows: [["USD", 0.00]]`, `row_count: 1`.

## 4. Database Schema

Database `ecom`. Money as `NUMERIC(12,2)`; explicit `currency` on `orders` (default `'USD'`).

```sql
customers(
  customer_id   BIGINT PRIMARY KEY,
  first_name    TEXT NOT NULL,
  last_name     TEXT NOT NULL,
  email         TEXT UNIQUE NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
)

products(
  product_id    BIGINT PRIMARY KEY,
  name          TEXT NOT NULL,
  category      TEXT NOT NULL,
  price         NUMERIC(12,2) NOT NULL CHECK (price >= 0),
  stock         INTEGER NOT NULL DEFAULT 0 CHECK (stock >= 0)
)

orders(
  order_id       BIGINT PRIMARY KEY,
  customer_id    BIGINT NOT NULL REFERENCES customers(customer_id),
  order_date     TIMESTAMPTZ NOT NULL,
  currency       TEXT NOT NULL DEFAULT 'USD',
  status         TEXT NOT NULL DEFAULT 'completed'
    CHECK (status IN ('pending','paid','shipped','completed','cancelled'))
)

order_items(
  order_item_id  BIGINT PRIMARY KEY,
  order_id       BIGINT NOT NULL REFERENCES orders(order_id),
  product_id     BIGINT NOT NULL REFERENCES products(product_id),
  quantity       INTEGER NOT NULL CHECK (quantity > 0),
  unit_price     NUMERIC(12,2) NOT NULL CHECK (unit_price >= 0)
)
```

Seed: ~40 customers, ~30 products, ~600 orders spanning Jan 2026–Nov 2026 with deterministic weights so October 2026 has a known, reproducible total across eligible statuses. `order_items.unit_price` is a snapshot at order time. Includes a deliberately empty month and a genuine-zero scenario for the result-semantics tests.

## 5. Roles & Security Model (credential separation)

Three roles, separated by lifecycle:
- `app_owner` — owns schema/objects; runs DDL + seed. Used **only** by `init_db.py`. Credentials live in `DB_OWNER_*` env vars, read only by the init script, **never** imported into the app.
- `app_introspect` — least-privilege catalog reader. `GRANT USAGE ON SCHEMA public`; `GRANT SELECT` on `information_schema` and the catalog views needed for introspection; **no** table write, **no** DDL, **no** access to administrative functions. Used by `db/schema.py` at runtime.
- `app_reader` — executes untrusted SQL. `GRANT USAGE ON SCHEMA public`; `GRANT SELECT` on each application table. `REVOKE` all write/DDL. No access to admin tables or functions. Used by `db/executor.py` at runtime.

The FastAPI app's settings/config expose only `app_introspect` and `app_reader` connection configs. The app starts and serves traffic without `app_owner`/superuser credentials present. Execution always uses `app_reader` and wraps every query in `BEGIN READ ONLY`, so even a bypassed validator cannot mutate data. **Database permissions are the final security boundary.**

## 6. SQL Generation Flow

Prompt structure (versioned, in `prompts/sql_generation.py`):
- System message: role and hard constraints — PostgreSQL dialect; only listed tables/columns in `public`; respect FKs; read-only `SELECT` only; no mutations; no assumptions about undefined business terms or date ranges; ask for clarification when ambiguous; **use the documented metric definitions and date convention**.
- User message: the question + compact schema block + **metric definitions block** (sales = `SUM(quantity*unit_price)` over eligible statuses `('paid','shipped','completed')`, group by currency) + **date convention** (inclusive start, exclusive end) + current-date hint.
- Response contract: JSON `{ "clarification_needed": bool, "sql": string|null, "note": string|null }`. Parsed defensively (tolerant of surrounding prose); parse failures become `502 llm_error`.

Schema block example:
```
customers(customer_id:bigint PK, first_name:text, last_name:text, email:text, created_at:timestamptz)
products(product_id:bigint PK, name:text, category:text, price:numeric, stock:int)
orders(order_id:bigint PK, customer_id:bigint FK->customers.customer_id, order_date:timestamptz, currency:text, status:text)
order_items(order_item_id:bigint PK, order_id:bigint FK->orders.order_id, product_id:bigint FK->products.product_id, quantity:int, unit_price:numeric)
Relationships: orders.customer_id -> customers.customer_id; order_items.order_id -> orders.order_id; order_items.product_id -> products.product_id
Allowed schema: public only. Allowed tables: customers, products, orders, order_items.
Metric: sales = SUM(order_items.quantity * order_items.unit_price) where orders.status IN ('paid','shipped','completed'), GROUP BY orders.currency.
Dates: half-open [start, end), e.g. October 2026 => order_date >= '2026-10-01' AND order_date < '2026-11-01'.
Today (hint): 2026-11-20.
```

## 7. SQL Execution Security (defense in depth)

Layer 1 — **AST validation** (`pglast`), authoritative application-side gate:
- Parse with `pglast.parse(sql)`. Require exactly one top-level statement.
- Allowed top-level: `SelectStmt` (incl. CTE-bearing `WITH`). Reject everything else.
- **Schema restriction**: all `RangeVar` (table refs) must resolve to schema `public` and a table in the allowlist (`customers, products, orders, order_items`). Reject any other schema (`pg_catalog`, `information_schema`, `pg_*`, `public.<other>`) or any other relation.
- Walk all nodes; allowlist: column refs, exprs, joins, group by, order by, limit, CTEs, set ops (`UNION` of selects), subqueries. Reject any of: `InsertStmt`, `UpdateStmt`, `DeleteStmt`, `TruncateStmt`, `CreateStmt`, `DropStmt`, `AlterTableStmt`, `GrantStmt`, `RevokeStmt`, `TransactionStmt`, `CopyStmt`, `CallStmt`, `DoStmt`, and any node outside the allowlist.
- **Function allowlist**: only safe read-only functions (`SUM, COUNT, AVG, MIN, MAX, COALESCE, NULLIF, LOWER, UPPER, EXTRACT, DATE_TRUNC, DATE_PART, TO_CHAR, ROUND, ABS, FLOOR, CEIL, GREATEST, LEAST, NOW`). Reject any other `FuncCall` (no `pg_sleep`, `lo_*`, `pg_read_file`, `dblink`, `COPY`-related, superuser functions, etc.). Reject any `FuncCall` with a `VARIADIC`/`aggregate`/`window` form not explicitly allowed.
- No regex reliance; the parser/AST is authoritative.

Layer 2 — **least privilege**: `app_reader` has only `SELECT` on application tables; `app_introspect` has only catalog reads. No role can write or run DDL/admin functions.

Layer 3 — **read-only transaction**: `BEGIN READ ONLY`; any write attempt fails at the DB.

Layer 4 — **resource caps**: `SET LOCAL statement_timeout = <ms>` is the **authoritative** cap (a row `LIMIT` does not prevent expensive sorts/hashes/cross-joins that run before the limit). A `FETCH` row cap is secondary. Application-level **concurrency semaphore** (`MAX_CONCURRENT_QUERIES`) bounds parallel execution.

Layer 5 — **error sanitization**: DB driver errors are caught and mapped to generic messages; raw SQL errors, credentials, and connection strings never returned.

> **Final boundary**: even if Layer 1 were bypassed, Layers 2–3 prevent mutation and Layer 4 bounds cost. The validator and DB permissions are complementary, not redundant substitutes.

## 8. Final Answer Flow

Prompt (versioned, `prompts/final_answer.py`):
- System: answer only from provided rows/columns; preserve numeric precision; reference currency only if a `currency` column is in the result; **distinguish the three result cases** (empty set / NULL aggregate / genuine zero); separate facts from interpretation; be concise.
- User: original question, executed SQL, columns + types, rows (JSON, preserving `null`), and a result-case hint (`empty` | `null_aggregate` | `rows`) computed by the executor from the returned data.
- Output: plain-text answer string. Truncation guards for large result sets (send a summarized sample + count to the LLM; the API still returns the full capped rows).

Result-case detection (executor):
- `rows == []` → `empty`.
- single-row aggregate with a `null` value → `null_aggregate`.
- otherwise → `rows` (including the `0.00` genuine-zero case).

## 9. Error Handling & Mock Provider

### 9.1 Domain exceptions → API status
`InvalidQuestionError`→400 `invalid_question`; `SQLValidationError`→422 `sql_validation_failed` (no DB call); `LLMError`/`LLMParseError`→502 `llm_error`; `DatabaseUnavailableError`→503 `database_unavailable`; `SQLError`→502 `query_execution_failed` (incl. statement timeout); `RateLimitedError`→429 `rate_limited`; unhandled→500 `internal_error`. All include `request_id`; details logged, not returned.

### 9.2 Mock LLM adapter — documented fixtures
The mock maps a **finite, documented** set of fixture questions (matched by normalized substring, case-insensitive) to fixed responses; anything else returns a deterministic clarification. The mock does **not** generate SQL for arbitrary questions. Fixtures:

| Fixture question (substring) | Mock returns | Notes |
|---|---|---|
| `total sales in october 2026` | `{clarification_needed:false, sql:"<correct sales query for Oct 2026, eligible statuses, group by currency>"}` | canonical answerable case |
| `total sales in <empty month>` (e.g., a seeded no-order month) | `{clarification_needed:false, sql:"<sales query for that month, group by currency>"}` | yields empty rows in integration |
| `how many orders in october 2026` | `{clarification_needed:false, sql:"<COUNT query for Oct 2026>"}` | count case |
| `show me the thing` / `garbage xyz` | `{clarification_needed:true, note:"The mock provider only supports documented fixture questions."}` | clarification case |
| any other input | `{clarification_needed:true, note:"The mock provider only supports documented fixture questions."}` | never fabricates |

Tests assert against these fixtures only. The integration test uses the real Postgres + mock so the "total sales in October 2026" answer is verified against actual seeded data (not a mocked number).

## 10. Docker Architecture & Networking Modes

### 10.1 Local development (`compose.yaml`)
- `postgres`: image `postgres:16`, persistent named volume `pgdata`, healthcheck `pg_isready -U app_owner -d ecom`, restart `unless-stopped`. **Not published to the host.**
- `backend`: builds `backend/Dockerfile`, depends_on healthy postgres, env from `.env`, healthcheck `GET /health`, restart `unless-stopped`. Talks to postgres via service name `postgres:5432`. **Publishes its port to `127.0.0.1` only** so the browser on the host can reach it (loopback; not exposed to the LAN/public).
- `frontend`: builds `frontend/Dockerfile` (Next.js standalone), `NEXT_PUBLIC_API_URL=http://localhost:<backend-host-port>` (browser-reachable), restart `unless-stopped`.
- One internal bridge network; postgres reachable only by name from backend; postgres never published.

**Key principle**: in local mode the browser (host) reaches the backend at `http://localhost:<port>`; `NEXT_PUBLIC_API_URL` therefore points at the host loopback, not the internal service name. CORS allows `http://localhost:3000`.

### 10.2 Future production (AWS EC2 + Caddy + Vercel) — design only
- **Vercel (frontend)**: standalone Next.js build; `NEXT_PUBLIC_API_URL=https://api.<domain>` (browser-reachable over HTTPS). No server-side backend calls, so no Vercel serverless data path.
- **EC2 (backend+db)**: same `compose.yaml` plus a **Caddy** sidecar terminating TLS and reverse-proxying `https://api.<domain>` → backend:8000. Caddy is the only public entry to the backend; Postgres stays internal. `docker compose up -d` on boot via systemd; Postgres data on attached EBS; `pg_dump` cron backup.
- **CORS**: production allowlist = the Vercel origin only.
- **Resource limits**: `deploy.resources.limits` tuned for a t3.small; single FastAPI worker (scale later); `statement_timeout` caps per-query cost.
- **Observability**: structured logs for `journalctl`/shipping; `/health` for a load-balancer target.

No AWS/Vercel/Caddy resources are created in Phase 1; the design only ensures nothing blocks them. `NEXT_PUBLIC_API_URL` is the single knob that switches local↔production networking.

## 11. Future Deployment Considerations (design now, build later)

- Environment-specific CORS allowlist via env (local: `http://localhost:3000`; prod: Vercel origin).
- LLM usage-limit config keys (`LLM_MAX_TOKENS_PER_REQUEST`, `LLM_MAX_REQUESTS_PER_MINUTE`, `LLM_MONTHLY_CAP`) exist in settings for future metering; not enforced in Phase 1.
- Rate limiter is in-memory token-bucket now, interface designed to swap for Redis-backed in production.
- Credential separation means production only ships `app_introspect`/`app_reader` secrets to the app; owner credentials stay in a restricted init/migration path only.

## 12. Folder Structure

```
text-to-sql/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── core/{__init__.py,logging.py,errors.py}
│   │   ├── middleware.py
│   │   ├── db/{__init__.py,connections.py,schema.py,executor.py}
│   │   ├── llm/{__init__.py,base.py,factory.py,openai_adapter.py,anthropic_adapter.py,mock_adapter.py}
│   │   ├── prompts/{__init__.py,sql_generation.py,final_answer.py}
│   │   ├── pipeline/{__init__.py,orchestrator.py,sql_generator.py,sql_validator.py,answer_generator.py}
│   │   └── api/{__init__.py,routes/{__init__.py,query.py,health.py}}
│   ├── db/{schema.sql,seed.sql,roles.sql}
│   ├── scripts/init_db.py
│   ├── tests/{conftest.py,test_validator.py,test_generator_parsing.py,test_executor.py,test_answer.py,test_api.py,test_errors.py,test_limits.py}
│   ├── tests/integration/{test_pipeline_integration.py}
│   ├── Dockerfile
│   ├── pyproject.toml
│   ├── .env.example
│   └── .dockerignore
├── frontend/
│   ├── src/{app/page.tsx,components/*,lib/{api.ts,types.ts}}
│   ├── Dockerfile
│   ├── package.json
│   ├── tsconfig.json
│   ├── tailwind.config.ts
│   ├── next.config.js
│   ├── .env.example
│   └── .dockerignore
├── compose.yaml
├── .env.example
├── .gitignore
├── README.md
└── .kiro/specs/text-to-sql/{requirements.md,design.md,tasks.md}
```
