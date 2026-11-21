"""Task 5.4 — pglast AST validator: positives, negatives, nested/CTE security."""
from __future__ import annotations

import pytest

from app.core.errors import SQLValidationError
from app.pipeline.sql_validator import validate_sql

SALES = (
    "SELECT o.currency, SUM(oi.quantity * oi.unit_price) AS total_sales "
    "FROM order_items oi JOIN orders o ON oi.order_id = o.order_id "
    "WHERE o.status IN ('paid','shipped','completed') "
    "AND o.order_date >= '2026-10-01' AND o.order_date < '2026-11-01' "
    "GROUP BY o.currency"
)

POSITIVE = [
    "SELECT 1",
    "SELECT * FROM customers",
    SALES,
    "WITH t AS (SELECT 1) SELECT * FROM t",
    "WITH a AS (SELECT customer_id FROM customers), b AS (SELECT customer_id FROM orders) "
    "SELECT * FROM a JOIN b USING (customer_id)",
    "SELECT count(*) FROM orders",
    "SELECT count(distinct status) FROM orders",
    "SELECT * FROM (SELECT customer_id FROM customers) s",
    "SELECT customer_id FROM customers WHERE customer_id IN (SELECT customer_id FROM orders)",
    "SELECT customer_id FROM customers UNION SELECT customer_id FROM orders",
    "SELECT customer_id, count(*) FROM orders GROUP BY customer_id ORDER BY count(*) DESC LIMIT 10",
    "SELECT coalesce(status,'x') AS s, lower(name) AS n, date_trunc('month', order_date) AS m, "
    "extract(year FROM order_date) AS y FROM orders JOIN customers ON orders.customer_id=customers.customer_id",
    "SELECT count(*) OVER () FROM customers",              # window aggregate now allowed
    "SELECT pg_catalog.now()",                             # pg_catalog-qualified allowlisted function
    "SELECT * FROM customers ORDER BY created_at DESC LIMIT 5",
    "SELECT status, count(*) FROM orders WHERE order_date < '2026-11-01' GROUP BY status HAVING count(*) > 1",
    "SELECT min(price), max(price), round(avg(price), 2) FROM products",
]

NEGATIVE = [
    "SELECT 1; SELECT 2",                                 # multiple statements
    "INSERT INTO customers VALUES (1)",
    "UPDATE customers SET first_name='x' WHERE customer_id=1",
    "DELETE FROM customers",
    "TRUNCATE TABLE customers",
    "CREATE TABLE x (id int)",
    "ALTER TABLE customers ADD COLUMN x int",
    "DROP TABLE customers",
    "GRANT SELECT ON customers TO app_reader",
    "CALL foo()",
    "DO $$ BEGIN PERFORM 1; END $$",
    "COPY customers TO '/tmp/x'",
    "SET statement_timeout = 0",
    "SELECT * INTO newt FROM customers",                   # SELECT INTO
    "SELECT * FROM customers FOR UPDATE",                  # locking clause
    "SELECT pg_sleep(1)",                                  # unsafe function
    "SELECT public.lower('a')",                            # schema-qualified (non-pg_catalog) function
    "SELECT * FROM pg_catalog.pg_tables",                  # non-public schema
    "SELECT * FROM information_schema.tables",             # non-public schema
    "SELECT * FROM rogue",                                 # non-allowlisted table
    "WITH d AS (DELETE FROM customers RETURNING 1) SELECT * FROM d",  # DML in CTE (nested)
    "SELECT * FROM (DELETE FROM customers RETURNING *) s",            # nested DML subquery (parse error)
    "SELECT * FROM customers; DROP TABLE customers",      # multi-statement with DDL
    "SELECT * FROM customers WHERE customer_id IN (SELECT customer_id FROM rogue)",  # nested disallowed table
    "SELECT generate_series(1,10)",                        # non-allowlisted function
    "SELECT lo_export(1)",                                 # unsafe function
]


@pytest.mark.parametrize("sql", POSITIVE)
def test_accepts_safe_selects(sql):
    validated = validate_sql(sql)
    assert validated.sql == sql


@pytest.mark.parametrize("sql", NEGATIVE)
def test_rejects_unsafe_statements(sql):
    with pytest.raises(SQLValidationError):
        validate_sql(sql)


def test_cte_name_not_treated_as_physical_table():
    # 't' is a CTE, not an unknown table -> must be accepted.
    assert validate_sql("WITH t AS (SELECT 1) SELECT * FROM t").sql == "WITH t AS (SELECT 1) SELECT * FROM t"


def test_cte_does_not_shadow_disallowed_physical_access():
    # A CTE named 'orders' shadows the table; the CTE body is read-only, so the
    # outer reference resolves to the CTE (allowed). The CTE itself must be safe.
    assert validate_sql("WITH orders AS (SELECT 1) SELECT * FROM orders").sql.startswith("WITH orders AS")


# ---------------------------------------------------------------------------
# Security hardening (Task 6.4): additional nested / unsafe constructs.
# ---------------------------------------------------------------------------
ADDITIONAL_POSITIVE = [
    "SELECT * FROM customers;",  # trailing semicolon, single statement
    "WITH RECURSIVE t AS (SELECT 1 UNION ALL SELECT 1) SELECT * FROM t",
    "SELECT * FROM customers c WHERE c.customer_id = ANY (SELECT customer_id FROM orders)",
    "SELECT * FROM customers WHERE EXISTS (SELECT 1 FROM orders WHERE orders.customer_id = customers.customer_id)",
    "SELECT * FROM customers c1 JOIN LATERAL (SELECT 1) c2 ON true",
]

ADDITIONAL_NEGATIVE = [
    "SELECT * FROM customers FOR SHARE",                                 # locking (share)
    "SELECT (SELECT pg_sleep(1))",                                       # nested unsafe function
    "SELECT * FROM customers WHERE customer_id IN (SELECT generate_series(1,10))",  # nested disallowed fn
    "SELECT currval('x')",                                              # non-allowlisted function
]


@pytest.mark.parametrize("sql", ADDITIONAL_POSITIVE)
def test_accepts_additional_safe_selects(sql):
    assert validate_sql(sql).sql == sql


@pytest.mark.parametrize("sql", ADDITIONAL_NEGATIVE)
def test_rejects_additional_unsafe(sql):
    with pytest.raises(SQLValidationError):
        validate_sql(sql)


def test_validation_runs_before_execution_contract():
    # The validator is a pure function; calling it never touches a database.
    # This documents the contract that unsafe SQL is rejected pre-execution.
    with pytest.raises(SQLValidationError):
        validate_sql("SELECT * FROM customers; DROP TABLE orders")


# ---------------------------------------------------------------------------
# Phase 2 — analytic / window function tests
# ---------------------------------------------------------------------------
MOM_SQL = (
    "SELECT date_trunc('month', order_date) AS month, "
    "SUM(oi.quantity * oi.unit_price) AS revenue, "
    "LAG(SUM(oi.quantity * oi.unit_price)) OVER (ORDER BY date_trunc('month', order_date)) AS prev_revenue "
    "FROM order_items oi JOIN orders o ON oi.order_id = o.order_id "
    "WHERE o.status IN ('paid','shipped','completed') AND o.currency = 'USD' "
    "AND o.order_date >= '2026-01-01' AND o.order_date < '2027-01-01' "
    "GROUP BY date_trunc('month', order_date) ORDER BY month"
)

ROLLING_AVG_SQL = (
    "WITH monthly AS ("
    "SELECT date_trunc('month', order_date) AS month, SUM(oi.quantity * oi.unit_price) AS revenue "
    "FROM order_items oi JOIN orders o ON oi.order_id = o.order_id "
    "WHERE o.status IN ('paid','shipped','completed') AND o.currency = 'USD' "
    "AND o.order_date >= '2026-01-01' AND o.order_date < '2027-01-01' "
    "GROUP BY date_trunc('month', order_date)"
    ") SELECT month, revenue, "
    "AVG(revenue) OVER (ORDER BY month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) AS rolling_avg "
    "FROM monthly ORDER BY month"
)

CUMULATIVE_SQL = (
    "WITH monthly AS ("
    "SELECT date_trunc('month', order_date) AS month, o.currency, "
    "SUM(oi.quantity * oi.unit_price) AS revenue "
    "FROM order_items oi JOIN orders o ON oi.order_id = o.order_id "
    "WHERE o.status IN ('paid','shipped','completed') "
    "AND o.order_date >= '2026-01-01' AND o.order_date < '2027-01-01' "
    "GROUP BY date_trunc('month', order_date), o.currency"
    ") SELECT month, currency, revenue, "
    "SUM(revenue) OVER (PARTITION BY currency ORDER BY month) AS cumulative_revenue "
    "FROM monthly ORDER BY currency, month"
)

TOP5_SQL = (
    "WITH ranked AS ("
    "SELECT c.customer_id, c.first_name, c.last_name, o.currency, "
    "SUM(oi.quantity * oi.unit_price) AS total_spending, "
    "ROW_NUMBER() OVER (PARTITION BY o.currency ORDER BY SUM(oi.quantity * oi.unit_price) DESC) AS rn "
    "FROM customers c JOIN orders o ON o.customer_id = c.customer_id "
    "JOIN order_items oi ON oi.order_id = o.order_id "
    "WHERE o.status IN ('paid','shipped','completed') "
    "AND o.order_date >= '2026-10-01' AND o.order_date < '2026-11-01' "
    "GROUP BY c.customer_id, c.first_name, c.last_name, o.currency"
    ") SELECT first_name, last_name, currency, total_spending "
    "FROM ranked WHERE rn <= 5 ORDER BY currency, total_spending DESC"
)

WINDOW_POSITIVE = [
    MOM_SQL,
    ROLLING_AVG_SQL,
    CUMULATIVE_SQL,
    TOP5_SQL,
    "SELECT row_number() OVER () AS rn, customer_id FROM customers",
    "SELECT rank() OVER (PARTITION BY status ORDER BY order_date) FROM orders",
    "SELECT dense_rank() OVER (ORDER BY order_date DESC) FROM orders",
    "SELECT lead(order_date) OVER (ORDER BY order_date) FROM orders",
    "SELECT first_value(order_date) OVER (ORDER BY order_date) FROM orders",
    "SELECT sum(unit_price) OVER (PARTITION BY order_id) FROM order_items",
    "SELECT avg(unit_price) OVER (ROWS BETWEEN 2 PRECEDING AND CURRENT ROW) FROM order_items",
    "SELECT count(*) OVER () AS total FROM customers",
]

WINDOW_NEGATIVE = [
    # Unsafe functions that happen to be called with OVER must still be blocked
    "SELECT pg_sleep(0) OVER () FROM customers",
    "SELECT unnest(ARRAY[1,2,3]) OVER () FROM customers",
    # Non-window functions with OVER that aren't in the window allowlist
    "SELECT lower(first_name) OVER () FROM customers",
]


@pytest.mark.parametrize("sql", WINDOW_POSITIVE)
def test_accepts_window_functions(sql):
    validated = validate_sql(sql)
    assert validated.sql == sql


@pytest.mark.parametrize("sql", WINDOW_NEGATIVE)
def test_rejects_unsafe_window_usage(sql):
    with pytest.raises(SQLValidationError):
        validate_sql(sql)


def test_destructive_sql_still_blocked():
    for sql in [
        "DROP TABLE orders",
        "DELETE FROM customers",
        "INSERT INTO products VALUES (1,'x','y',1.00,0)",
        "UPDATE orders SET status='cancelled' WHERE order_id=1",
        "TRUNCATE order_items",
    ]:
        with pytest.raises(SQLValidationError):
            validate_sql(sql)
