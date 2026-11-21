# Text-to-SQL — Phase 1

An AI-powered web application that answers natural-language questions about a PostgreSQL e-commerce database. The system generates PostgreSQL SQL via an LLM, validates it with a real AST parser, executes it against a read-only database role, and returns a grounded natural-language answer.

## Architecture

```
Browser (Next.js) → FastAPI backend → pglast SQL validator → asyncpg (read-only role) → PostgreSQL 16
                         ↑
                    LLM adapter (mock / OpenAI-compatible / Anthropic)
```

**Technology stack**
- Frontend: Next.js 15 · TypeScript · Tailwind CSS 4
- Backend: Python 3.12 · FastAPI · SQLAlchemy · asyncpg · pglast
- Database: PostgreSQL 16
- LLM: provider-agnostic (default: mock, no key required)
- Infrastructure: Docker · Docker Compose

## Prerequisites

- Docker Desktop (or Docker Engine + Compose plugin)
- Node 20+ and npm (for local frontend development only)
- Python 3.12+ (for local backend development only)

## Environment Setup

```bash
cp .env.example .env
```

Edit `.env` and set real passwords for all `change_me_*` values. Keep everything else as-is for local development.

**Never commit `.env`.** It is listed in `.gitignore`.

## Starting the Stack

```bash
# First run (builds images, runs DB init, starts services)
docker compose up --build -d

# Subsequent runs
docker compose up -d

# Check health
docker compose ps
```

| URL | Service |
|-----|---------|
| http://localhost:3000 | Frontend (Next.js chat UI) |
| http://localhost:8000 | Backend API |
| http://localhost:8000/health | Health endpoint |

## Stopping

```bash
docker compose down          # stop and remove containers (keeps data volume)
docker compose down -v       # also remove the PostgreSQL data volume
```

## Example Questions (mock LLM provider)

The default `LLM_PROVIDER=mock` only answers documented fixture questions:

| Question | Expected result |
|---|---|
| `What were the total sales in October 2026?` | USD 31,965.91 |
| `total sales in august 2026` | Empty result (no eligible orders in August) |
| `how many orders in october 2026` | Count of orders |
| Any other question | Clarification response |

To use a real LLM, set in `.env`:
```
LLM_PROVIDER=openai
LLM_API_KEY=sk-...
LLM_MODEL=gpt-4o-mini
LLM_BASE_URL=https://api.openai.com/v1   # or any OpenAI-compatible endpoint
```

## Running Tests

**Backend** (requires the PostgreSQL container running, or use the compose stack):
```bash
cd backend
# With compose stack running:
DB_HOST=127.0.0.1 DB_PORT=8432 ... python -m pytest -q

# Or with the Task 2 verification container:
DB_HOST=127.0.0.1 DB_PORT=5433 DB_NAME=ecom \
  DB_INTROSPECT_PASSWORD=intropw DB_READER_PASSWORD=readerpw \
  python -m pytest -q
```

**Frontend** (no container needed):
```bash
cd frontend
npm test          # vitest run (16 tests)
npm run typecheck # tsc --noEmit
npm run build     # production build
```

## Three-Role Database Model

| Role | Purpose | Used by |
|---|---|---|
| `app_owner` | DDL + seed | `init_db.py` only (init service) |
| `app_introspect` | Catalog reads | FastAPI schema introspection |
| `app_reader` | Table SELECT | FastAPI SQL execution |

The FastAPI application **never receives** `app_owner` or admin credentials. The `init` service runs once at startup and exits; the `backend` service has only `DB_INTROSPECT_*` and `DB_READER_*` in its environment.

## API Contract

`POST /api/v1/query`
```json
{ "question": "What were the total sales in October 2026?" }
```

Success response:
```json
{
  "status": "success",
  "question": "...",
  "sql": "SELECT ...",
  "columns": ["currency", "total_sales"],
  "rows": [["USD", "31965.91"]],
  "row_count": 1,
  "truncated": false,
  "answer": "Total sales in October 2026 were USD 31965.91.",
  "request_id": "abc123"
}
```

`GET /health` → `{"status":"ok","components":{"database":"ok"}}`

## Security Limitations

- **SQL validation** uses `pglast` (real PostgreSQL parser AST). Database permissions (`app_reader` read-only role + `BEGIN READ ONLY` transaction) are the **final** security boundary.
- **Mock LLM**: the `mock` provider answers only documented fixture questions. Use a real provider for production.
- **Rate limiter** is in-memory and process-local. Replace with a Redis-backed limiter before multi-instance production.
- **Vitest dev-dependency vulnerabilities**: three moderate-to-critical CVEs exist in `vitest@3.x` (dev-only). They are **not present** in the production Docker image. Upgrading vitest to v5 is a breaking change deferred to a future task.
- Passwords in `.env` are development-only placeholders. Use strong, unique secrets and a secrets manager in production.

## Phase 1 Boundaries

The following features are **out of scope** for Phase 1 and not implemented:

- Phase 2: Charts and data visualization
- Phase 3: Embeddings, vector DB, dynamic few-shot retrieval
- Phase 4: Ambiguity resolution / clarification dialogue
- Phase 5: Agentic SQL error correction / retry loops

## Troubleshooting

| Symptom | Fix |
|---|---|
| `backend` unhealthy | Check `docker compose logs backend`; ensure `init` completed (`docker compose ps`) |
| `init` service keeps restarting | It shouldn't — it has `restart: "no"`. Check `docker compose logs init` for DB password errors |
| Frontend shows "Something went wrong" | Check browser console for the `request_id`; look it up in `docker compose logs backend` |
| `GET /health` returns `{"status":"degraded"}` | Backend can't reach PostgreSQL; check `DB_HOST=postgres` in backend env |
| Questions outside the fixture set return "Clarification needed" | Expected behaviour with `LLM_PROVIDER=mock`. Set a real provider in `.env` |
