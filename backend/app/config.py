"""Application configuration — the single source of truth for environment-based config.

SECURITY: this module exposes ONLY runtime database credentials
(app_introspect / app_reader). The bootstrap superuser (DB_ADMIN_*) and the
schema-owner (DB_OWNER_*) credentials are intentionally NOT present here;
they live in a separate namespace consumed only by backend/scripts/init_db.py.
The FastAPI process must never receive owner/admin credentials.
"""
from __future__ import annotations

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # ---- Database server (shared) ----
    DB_HOST: str = "127.0.0.1"
    DB_PORT: int = 5432
    DB_NAME: str = "ecom"

    # ---- Runtime database credentials ONLY (no owner/admin here) ----
    DB_INTROSPECT_USER: str = "app_introspect"
    DB_INTROSPECT_PASSWORD: str = ""
    DB_READER_USER: str = "app_reader"
    DB_READER_PASSWORD: str = ""

    # ---- Connection pool sizing / timeouts ----
    DB_POOL_MIN_SIZE: int = Field(1, ge=0)
    DB_POOL_MAX_SIZE: int = Field(10, ge=1)
    DB_POOL_COMMAND_TIMEOUT_S: float = Field(30.0, gt=0)

    # ---- Query resource limits ----
    QUERY_ROW_LIMIT: int = Field(1000, ge=1)
    QUERY_STATEMENT_TIMEOUT_MS: int = Field(10000, ge=0)
    MAX_CONCURRENT_QUERIES: int = Field(10, ge=1)

    # ---- Schema introspection ----
    SCHEMA_CACHE_TTL_S: int = Field(300, ge=0)
    SCHEMA_ALLOWED_TABLES: str = "customers,products,orders,order_items"

    # ---- LLM (used by Task 4+; declared here as the single source of truth) ----
    LLM_PROVIDER: str = "mock"
    LLM_API_KEY: str = ""
    LLM_BASE_URL: str = ""
    LLM_MODEL: str = ""
    LLM_REQUEST_TIMEOUT_S: float = Field(30.0, gt=0)
    LLM_MAX_TOKENS_PER_REQUEST: int = Field(0, ge=0)
    LLM_MAX_REQUESTS_PER_MINUTE: int = Field(0, ge=0)
    LLM_MONTHLY_CAP: int = Field(0, ge=0)

    # ---- API / web (used by Task 6+) ----
    CORS_ALLOW_ORIGINS: str = "http://localhost:3000"
    MAX_REQUEST_BYTES: int = Field(8192, ge=1)
    MAX_QUESTION_LENGTH: int = Field(1000, ge=1)
    RATE_LIMIT_RPM: int = Field(60, ge=0)
    RATE_LIMIT_BURST: int = Field(10, ge=0)

    @property
    def allowed_tables(self) -> set[str]:
        return {t.strip() for t in self.SCHEMA_ALLOWED_TABLES.split(",") if t.strip()}

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ALLOW_ORIGINS.split(",") if o.strip()]


# Importable singleton for the running app. Tests construct a fresh Settings()
# so they can rely on the environment present at run time.
settings = Settings()
