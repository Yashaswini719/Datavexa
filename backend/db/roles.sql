-- =============================================================================
-- roles.sql — Least-privilege database roles (Phase 1)
-- =============================================================================
-- Three roles, separated by lifecycle:
--   app_owner      — DDL + seed only (used only by init_db.py; NEVER by the app)
--   app_introspect — catalog metadata reads only (runtime: schema introspection)
--   app_reader     — SELECT on approved e-commerce tables only (runtime: SQL exec)
--
-- Passwords are NOT hardcoded here. They are supplied at runtime by init_db.py
-- through session GUCs (app.owner_password, app.introspect_password,
-- app.reader_password), which keeps secrets out of SQL files and off the
-- command line. This file is idempotent and safe to re-run: roles are created
-- if missing, passwords are rotated if present, and grants/revokes repeat safely.
--
-- It is run as a superuser/admin (DB_ADMIN_*) by init_db.py.
-- =============================================================================

-- ---------------------------------------------------------------------------
-- 1. Create (or update) the three LOGIN roles with passwords from GUCs
-- ---------------------------------------------------------------------------
DO $$
DECLARE
    v_owner_pw      text := current_setting('app.owner_password', true);
    v_introspect_pw text := current_setting('app.introspect_password', true);
    v_reader_pw     text := current_setting('app.reader_password', true);
BEGIN
    IF v_owner_pw IS NULL OR v_introspect_pw IS NULL OR v_reader_pw IS NULL THEN
        RAISE EXCEPTION 'Required password GUCs (app.owner_password, app.introspect_password, app.reader_password) are not set';
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_owner') THEN
        EXECUTE format('CREATE ROLE app_owner LOGIN PASSWORD %L', v_owner_pw);
    ELSE
        EXECUTE format('ALTER ROLE app_owner LOGIN PASSWORD %L', v_owner_pw);
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_introspect') THEN
        EXECUTE format('CREATE ROLE app_introspect LOGIN PASSWORD %L', v_introspect_pw);
    ELSE
        EXECUTE format('ALTER ROLE app_introspect LOGIN PASSWORD %L', v_introspect_pw);
    END IF;

    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_reader') THEN
        EXECUTE format('CREATE ROLE app_reader LOGIN PASSWORD %L', v_reader_pw);
    ELSE
        EXECUTE format('ALTER ROLE app_reader LOGIN PASSWORD %L', v_reader_pw);
    END IF;
END $$;

-- ---------------------------------------------------------------------------
-- 2. Role attributes — none of these roles are privileged.
--    No SUPERUSER, CREATEDB, or CREATEROLE for any role (incl. app_owner).
-- ---------------------------------------------------------------------------
ALTER ROLE app_owner      NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
ALTER ROLE app_introspect NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
ALTER ROLE app_reader     NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;

-- ---------------------------------------------------------------------------
-- 3. Database-level privileges
--    Revoke broad PUBLIC grants, then allow the roles that need CONNECT.
-- ---------------------------------------------------------------------------
REVOKE CREATE, TEMPORARY ON DATABASE ecom FROM PUBLIC;
GRANT  CONNECT ON DATABASE ecom TO app_owner, app_introspect, app_reader;

-- ---------------------------------------------------------------------------
-- 4. Schema-level privileges (public)
--    By default PUBLIC cannot CREATE on public in PG15+, but we make it
--    explicit: only app_owner may create objects; readers get USAGE only.
-- ---------------------------------------------------------------------------
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
GRANT  USAGE, CREATE ON SCHEMA public TO app_owner;   -- owns objects it creates
GRANT  USAGE ON SCHEMA public TO app_introspect;      -- can resolve relations
GRANT  USAGE ON SCHEMA public TO app_reader;          -- can resolve relations

-- ---------------------------------------------------------------------------
-- 5. Table-level SELECT grants for the runtime read roles.
--    GRANT ... ON ALL TABLES is a no-op when no tables exist yet (first run);
--    init_db.py re-runs this statement after schema+seed so existing tables
--    are always covered. ALTER DEFAULT PRIVILEGES makes future tables created
--    by app_owner automatically readable by the two runtime roles.
-- ---------------------------------------------------------------------------
GRANT SELECT ON ALL TABLES IN SCHEMA public TO app_introspect;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO app_reader;

ALTER DEFAULT PRIVILEGES FOR ROLE app_owner IN SCHEMA public
    GRANT SELECT ON TABLES TO app_introspect, app_reader;

-- Hard-revoke any write/DDL privileges the read roles might inherit.
REVOKE INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER
    ON ALL TABLES IN SCHEMA public FROM app_introspect, app_reader;
REVOKE CREATE ON SCHEMA public FROM app_introspect, app_reader;

-- ---------------------------------------------------------------------------
-- 6. app_introspect: also read catalog views used for schema introspection.
--    information_schema.* and pg_catalog.* are SELECTable by PUBLIC by
--    default; we keep that for introspection only and do not grant anything
--    extra to app_reader.
-- ---------------------------------------------------------------------------
-- (No additional grant required: PUBLIC already has SELECT on information_schema
--  and pg_catalog system views. app_reader is intentionally NOT given any
--  catalog access beyond what PUBLIC grants.)

-- ---------------------------------------------------------------------------
-- 7. Sequence usage: tables use explicit BIGINT PKs (no sequences), so no
--    sequence grants are needed. Kept here as a documented non-action.
-- ---------------------------------------------------------------------------
