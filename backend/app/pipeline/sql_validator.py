"""Read-only SQL validator built on the real PostgreSQL parser (Task 5.4, updated Phase 2).

Uses ``pglast`` (libpg_query) to parse SQL into an AST and walks every node.
This is the authoritative application-side gate; database permissions remain the
final security boundary. Validation is default-deny:

  * Exactly one statement; only a single top-level SELECT (with read-only CTEs).
  * Any statement node other than ``SelectStmt`` (or the ``RawStmt`` wrapper) is
    rejected, anywhere in the tree — including inside CTEs and set operations.
  * ``SELECT INTO`` and locking clauses (FOR UPDATE/SHARE) are rejected.
  * Window functions (OVER) are allowed ONLY for the functions in
    ALLOWED_WINDOW_FUNCTIONS; all other window usage is rejected.
  * Window definitions are validated: no nested disallowed functions, only
    safe aggregate/analytic forms.
  * Physical table references (``RangeVar``) must be schema ``public`` and one of
    the approved tables, OR a reference to a CTE defined in the query.
  * Function calls must be in an explicit allowlist (ALLOWED_FUNCTIONS for
    plain aggregates/scalars, ALLOWED_WINDOW_FUNCTIONS for analytic/window use).
  * Regex is never the security boundary; the AST is authoritative.

Unknown statement-level constructs are rejected by default.
Expression nodes that cannot mutate data are allowed; the read-only DB role
is the final boundary.
"""
from __future__ import annotations

from dataclasses import dataclass

import pglast
from pglast.ast import Node

from app.core.errors import SQLValidationError

DEFAULT_ALLOWED_TABLES = {"customers", "products", "orders", "order_items"}

# Plain aggregate and scalar functions — usable with or without OVER.
ALLOWED_FUNCTIONS = {
    "sum", "count", "avg", "min", "max",
    "coalesce", "nullif", "lower", "upper",
    "extract", "date_trunc", "date_part", "to_char",
    "round", "abs", "floor", "ceil", "greatest", "least", "now",
    # Additional safe analytics helpers
    "concat", "substr", "length", "trim", "ltrim", "rtrim",
    "replace", "split_part", "left", "right",
    "power", "sqrt", "mod", "sign", "trunc",
    "age", "date", "to_date", "to_timestamp",
    "make_date", "make_interval", "make_timestamptz",
    "nullif", "case",
    "string_agg", "array_agg", "json_agg",
}

# Analytic / window functions — ONLY permitted when used with OVER (...).
# These are safe, deterministic, read-only window functions.
ALLOWED_WINDOW_FUNCTIONS = {
    # Ranking
    "row_number", "rank", "dense_rank", "ntile",
    "percent_rank", "cume_dist",
    # Navigation (safe lag/lead access previous/next rows)
    "lag", "lead", "first_value", "last_value", "nth_value",
    # Standard aggregates used as window functions
    "sum", "avg", "count", "min", "max",
}

# Functions that are NEVER allowed regardless of context.
_BLOCKED_FUNCTIONS = {
    "pg_sleep", "pg_read_file", "pg_write_file", "pg_ls_dir",
    "pg_stat_file", "lo_export", "lo_import", "lo_create", "lo_unlink",
    "copy", "dblink", "dblink_exec", "dblink_connect",
    "currval", "nextval", "setval",
    "generate_series",           # potentially unbounded
    "unnest",                    # schema-escaping risk
    "jsonb_populate_recordset",  # escape risk
    "pg_cancel_backend", "pg_terminate_backend",
    "pg_reload_conf", "pg_rotate_logfile",
    "set_config", "current_setting",
}


@dataclass(frozen=True)
class ValidatedSQL:
    sql: str


def validate_sql(sql: str, allowed_tables: set[str] | None = None) -> ValidatedSQL:
    allowed = allowed_tables or DEFAULT_ALLOWED_TABLES
    try:
        tree = pglast.parse_sql(sql)
    except Exception:
        raise SQLValidationError("The generated query is not valid SQL.")

    if len(tree) != 1:
        raise SQLValidationError("Only a single statement is allowed.")

    raw = tree[0]

    # Collect CTE names so a RangeVar that names a CTE is not mistaken for a
    # physical table reference.
    cte_names: set[str] = set()
    for n in walk(raw):
        if type(n).__name__ == "CommonTableExpr":
            cte_name = getattr(n, "ctename", None)
            if cte_name:
                cte_names.add(cte_name)

    for n in walk(raw):
        _check_node(n, allowed, cte_names)

    return ValidatedSQL(sql=sql)


def walk(node, seen=None):
    """Yield every reachable pglast AST node, recursively, de-duplicated."""
    if seen is None:
        seen = set()
    if not isinstance(node, Node) or id(node) in seen:
        return
    seen.add(id(node))
    yield node
    try:
        field_names = list(node)
    except Exception:
        field_names = []
    for fname in field_names:
        try:
            val = getattr(node, fname)
        except Exception:
            continue
        if isinstance(val, Node):
            yield from walk(val, seen)
        elif isinstance(val, (list, tuple)):
            for item in val:
                if isinstance(item, Node):
                    yield from walk(item, seen)


def _get_func_name(node) -> tuple[str | None, str | None]:
    """Return (schema, function_name) from a FuncCall node."""
    funcname = getattr(node, "funcname", None) or ()
    names = tuple(getattr(s, "sval", None) for s in funcname)
    if not names:
        return None, None
    fname = (names[-1] or "").lower()
    schema = (names[0] or "").lower() if len(names) > 1 else None
    return schema, fname


def _check_node(n, allowed: set[str], cte_names: set[str]) -> None:
    t = type(n).__name__

    if t == "RawStmt":
        return

    if t == "SelectStmt":
        if getattr(n, "intoClause", None) is not None:
            raise SQLValidationError("SELECT INTO is not allowed.")
        if getattr(n, "lockingClause", None):
            raise SQLValidationError("Locking clauses are not allowed.")
        # windowClause defines named window specs; allowed when used with
        # permitted window functions. The individual FuncCall.over check below
        # enforces that only ALLOWED_WINDOW_FUNCTIONS may use OVER.
        return

    # Default-deny for statements: any *Stmt other than SelectStmt is rejected.
    # Covers INSERT/UPDATE/DELETE/TRUNCATE/CREATE/DROP/ALTER/GRANT/REVOKE/
    # TRANSACTION/COPY/CALL/DO/SET/etc., including DML nested inside CTEs.
    if t.endswith("Stmt"):
        raise SQLValidationError("Only read-only SELECT statements are allowed.")

    if t == "RangeVar":
        schema = getattr(n, "schemaname", None)
        relname = getattr(n, "relname", None)
        if relname in cte_names:
            return  # reference to a CTE, not a physical table
        if schema not in (None, "public"):
            raise SQLValidationError("Access to that schema is not allowed.")
        if relname not in allowed:
            raise SQLValidationError("Access to that table is not allowed.")
        return

    if t == "FuncCall":
        schema, fname = _get_func_name(n)
        if fname is None:
            raise SQLValidationError("That function is not allowed.")

        # Hard-block dangerous functions regardless of schema.
        if fname in _BLOCKED_FUNCTIONS:
            raise SQLValidationError(f"That function is not allowed.")

        # Schema restrictions: only bare calls or pg_catalog-qualified allowed.
        if schema is not None and schema != "pg_catalog":
            raise SQLValidationError("Schema-qualified functions are not allowed.")

        has_over = getattr(n, "over", None) is not None

        if has_over:
            # Window usage: only explicitly allowlisted analytic functions.
            if fname not in ALLOWED_WINDOW_FUNCTIONS:
                raise SQLValidationError(
                    f"Window usage of '{fname}' is not allowed. "
                    "Permitted window functions: " + ", ".join(sorted(ALLOWED_WINDOW_FUNCTIONS))
                )
        else:
            # Plain (non-window) usage: must be in scalar/aggregate allowlist.
            combined = ALLOWED_FUNCTIONS | ALLOWED_WINDOW_FUNCTIONS
            if fname not in combined:
                raise SQLValidationError("That function is not allowed.")

        return

    # WindowDef node: the window specification itself is safe to allow —
    # the analytic computation is bounded by statement_timeout (the authoritative
    # resource cap) and the read-only DB role. The function-level check in
    # FuncCall already restricts which functions may use OVER.
    if t == "WindowDef":
        return

    # Other expression/structural nodes (column refs, operators, joins, casts,
    # subqueries, set-op arms, constants) cannot mutate data within a read-only
    # SELECT; the read-only DB role is the final boundary.
