# ── Text-to-SQL Backend ────────────────────────────────────────────────────
# python:3.12-slim; no dev extras at runtime; non-root user.
# No .env or secrets are ever COPY-ed; all config arrives via env vars.
# ───────────────────────────────────────────────────────────────────────────
FROM python:3.12-slim

ENV PIP_NO_CACHE_DIR=1 \
    PIP_QUIET=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

# 1. Install system tools needed at runtime (curl for the healthcheck).
#    Done as root before switching users.
RUN apt-get update -qq && apt-get install -y --no-install-recommends curl \
 && rm -rf /var/lib/apt/lists/*

# 2. Copy project definition and install Python dependencies (cached layer —
#    rebuilds only when pyproject.toml changes).
COPY pyproject.toml ./
RUN pip install --upgrade pip setuptools wheel \
 && pip install .

# 3. Copy application source (honours .dockerignore: no .env, .venv, tests).
COPY app/     ./app/
COPY db/      ./db/
COPY scripts/ ./scripts/

# 4. Create and switch to a non-root system user.
RUN adduser --system --no-create-home --group appuser \
 && chown -R appuser:appuser /app
USER appuser

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=10s --retries=3 \
  CMD curl -f http://localhost:8000/health || exit 1

CMD ["python", "-m", "uvicorn", "app.main:app", \
     "--host", "0.0.0.0", "--port", "8000", \
     "--workers", "1", "--no-access-log"]
