#!/usr/bin/env python3
"""
Database initialization for the Text-to-SQL application (Phase 1).

Privileged credentials (DB_ADMIN_* and DB_OWNER_*) are used ONLY during this
initialization. The FastAPI runtime never imports this module and is never
handed these credentials; the app uses only app_introspect / app_reader.

Order of operations:
  1. As admin (DB_ADMIN_*): create the database `ecom` if missing.
  2. As admin: create/refresh the three roles (app_owner, app_introspect,
     app_reader) with passwords supplied via session GUCs (never in the SQL
     file, never on the command line) and apply schema-level grants.
  3. As app_owner: run schema.sql (creates tables/indexes) and seed.sql
     (TRUNCATE + deterministic inserts, in one transaction).
  4. As admin: re-apply table-level SELECT grants so existing tables are covered.

Idempotent: every step is safe to re-run; seed.sql truncates before inserting,
so repeated execution reproduces identical data without duplicates.

Passwords are read from the environment and passed into PostgreSQL through
parameterized `set_config()` calls (no SQL injection, no command-line exposure).
They are never written to disk or printed to logs.

Usage:
    python backend/scripts/init_db.py
Required env:
    DB_ADMIN_PASSWORD, DB_OWNER_PASSWORD, DB_INTROSPECT_PASSWORD, DB_READER_PASSWORD
Optional env (defaults shown):
    DB_HOST=127.0.0.1 DB_PORT=5432 DB_NAME=ecom DB_ADMIN_USER=postgres
"""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

import psycopg

DB_DIR = Path(__file__).resolve().parent.parent / "db"

# Fixed role names for Phase 1 (see design.md §5). The app connects using these
# names; passwords come from the environment.
ROLE_OWNER = "app_owner"
ROLE_INTROSPECT = "app_introspect"
ROLE_READER = "app_reader"

_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def log(msg: str) -> None:
    print(f"[init_db] {msg}", flush=True)


def require_env(name: str) -> str:
    val = os.environ.get(name)
    if not val:
        sys.exit(f"[init_db] ERROR: required environment variable {name} is not set.")
    return val


def get_env(name: str, default: str) -> str:
    return os.environ.get(name, default)


def split_sql(sql: str) -> list[str]:
    """Split a SQL script into individual statements.

    Respects single-quoted strings (with '' escapes), dollar-quoted strings
    ($tag$...$tag$ including $$...$$), line comments (--), and block comments
    (/* ... */). Whitespace/comment-only fragments are discarded.
    """
    statements: list[str] = []
    i, n = 0, len(sql)
    cur: list[str] = []
    dollar_tag_re = re.compile(r"\$[A-Za-z0-9_]*\$")

    while i < n:
        c = sql[i]

        # line comment
        if c == "-" and i + 1 < n and sql[i + 1] == "-":
            j = sql.find("\n", i)
            if j == -1:
                cur.append(sql[i:])
                break
            cur.append(sql[i:j + 1])
            i = j + 1
            continue

        # block comment
        if c == "/" and i + 1 < n and sql[i + 1] == "*":
            j = sql.find("*/", i + 2)
            if j == -1:
                cur.append(sql[i:])
                break
            cur.append(sql[i:j + 2])
            i = j + 2
            continue

        # single-quoted string
        if c == "'":
            cur.append(c)
            i += 1
            while i < n:
                if sql[i] == "'":
                    if i + 1 < n and sql[i + 1] == "'":
                        cur.append("''")
                        i += 2
                        continue
                    cur.append("'")
                    i += 1
                    break
                cur.append(sql[i])
                i += 1
            continue

        # dollar-quoted string
        if c == "$":
            m = dollar_tag_re.match(sql, i)
            if m:
                tag = m.group(0)
                cur.append(tag)
                i = m.end()
                end = sql.find(tag, i)
                if end == -1:
                    cur.append(sql[i:])
                    break
                cur.append(sql[i:end + len(tag)])
                i = end + len(tag)
                continue
            cur.append(c)
            i += 1
            continue

        # statement terminator
        if c == ";":
            stmt = "".join(cur).strip()
            if stmt:
                statements.append(stmt)
            cur = []
            i += 1
            continue

        cur.append(c)
        i += 1

    tail = "".join(cur).strip()
    if tail:
        statements.append(tail)
    return statements


def run_script(conn: psycopg.Connection, sql_text: str, label: str) -> None:
    stmts = split_sql(sql_text)
    log(f"running {label}: {len(stmts)} statement(s)")
    cur = conn.cursor()
    for idx, stmt in enumerate(stmts, 1):
        try:
            cur.execute(stmt)
        except psycopg.Error as exc:
            preview = stmt.strip().splitlines()[0][:120] if stmt.strip() else "<empty>"
            sys.exit(f"[init_db] ERROR in {label} statement {idx}/{len(stmts)}: "
                     f"{exc.diag.message_primary}\n  near: {preview}")
    log(f"{label} OK")


def connect(*, user: str, password: str, dbname: str, host: str, port: int) -> psycopg.Connection:
    conn = psycopg.connect(host=host, port=port, user=user, password=password, dbname=dbname)
    conn.autocommit = True
    return conn


def main() -> int:
    host = get_env("DB_HOST", "127.0.0.1")
    port = int(get_env("DB_PORT", "5432"))
    db_name = get_env("DB_NAME", "ecom")
    admin_user = get_env("DB_ADMIN_USER", "postgres")

    admin_pw = require_env("DB_ADMIN_PASSWORD")
    owner_pw = require_env("DB_OWNER_PASSWORD")
    introspect_pw = require_env("DB_INTROSPECT_PASSWORD")
    reader_pw = require_env("DB_READER_PASSWORD")

    if not _IDENT_RE.match(db_name):
        sys.exit(f"[init_db] ERROR: DB_NAME must be a valid identifier; got {db_name!r}")

    schema_sql = (DB_DIR / "schema.sql").read_text(encoding="utf-8")
    roles_sql = (DB_DIR / "roles.sql").read_text(encoding="utf-8")
    seed_sql = (DB_DIR / "seed.sql").read_text(encoding="utf-8")

    # ---- 1. create database (admin) ------------------------------------------------
    log(f"connecting as admin to {host}:{port} (maintenance db 'postgres')")
    admin = connect(user=admin_user, password=admin_pw, dbname="postgres", host=host, port=port)
    try:
        admin.execute(f'CREATE DATABASE "{db_name}"')
        log(f"database {db_name!r} created")
    except psycopg.errors.DuplicateDatabase:
        log(f"database {db_name!r} already exists")
    admin.close()

    # ---- 2. roles + schema-level grants (admin, in ecom) --------------------------
    log(f"connecting as admin to database {db_name!r}")
    admin = connect(user=admin_user, password=admin_pw, dbname=db_name, host=host, port=port)
    cur = admin.cursor()
    # Pass secrets via parameterized set_config (session-level). Never interpolated.
    cur.execute("SELECT set_config('app.owner_password', %s, false)", (owner_pw,))
    cur.execute("SELECT set_config('app.introspect_password', %s, false)", (introspect_pw,))
    cur.execute("SELECT set_config('app.reader_password', %s, false)", (reader_pw,))
    run_script(admin, roles_sql, "roles.sql")
    admin.close()

    # ---- 3. schema + seed (app_owner) ---------------------------------------------
    log(f"connecting as {ROLE_OWNER} to database {db_name!r}")
    owner = connect(user=ROLE_OWNER, password=owner_pw, dbname=db_name, host=host, port=port)
    run_script(owner, schema_sql, "schema.sql")
    run_script(owner, seed_sql, "seed.sql")
    owner.close()

    # ---- 4. table-level grants on existing tables (admin) ------------------------
    log("re-applying table-level SELECT grants")
    admin = connect(user=admin_user, password=admin_pw, dbname=db_name, host=host, port=port)
    cur = admin.cursor()
    cur.execute(f"GRANT SELECT ON ALL TABLES IN SCHEMA public TO {ROLE_INTROSPECT}, {ROLE_READER}")
    cur.execute(f"GRANT USAGE ON SCHEMA public TO {ROLE_INTROSPECT}, {ROLE_READER}")
    cur.execute("ALTER DEFAULT PRIVILEGES FOR ROLE app_owner IN SCHEMA public "
                "GRANT SELECT ON TABLES TO app_introspect, app_reader")
    admin.close()

    log("initialization complete")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
