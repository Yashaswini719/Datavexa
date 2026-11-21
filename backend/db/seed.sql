-- =============================================================================
-- seed.sql — Deterministic synthetic e-commerce data (Phase 1)
-- =============================================================================
-- Run as: app_owner (owns the tables, so it can TRUNCATE).
-- Idempotent: truncates then reinserts deterministic rows, so re-running yields
--             byte-identical data. Wrapped in a single transaction; on any
--             error the whole seed rolls back and re-running is safe.
--
-- Determinism: every value is a pure function of its row index. No random().
-- Timezone is pinned to UTC so date comparisons are exact regardless of the
-- server's timezone setting.
--
-- Business metric (see requirements.md §6.1):
--   sales = SUM(order_items.quantity * order_items.unit_price)
--   over order_items JOIN orders, filtered to orders.status IN
--   ('paid','shipped','completed'). Totals are grouped by orders.currency.
--
-- Documented scenarios built into this dataset:
--   * October 2026  — canonical answerable month, all USD, eligible orders
--                     present (total computed from the DB, not hardcoded).
--   * August 2026    — orders exist but ONLY 'pending'/'cancelled' (no eligible
--                     sales). A sales query with GROUP BY returns 0 rows (empty
--                     result set); without GROUP BY returns one NULL row.
--   * 2026-06-10     — exactly one eligible order (order_id 61, status 'paid')
--                     whose line items all have unit_price = 0.00, so
--                     SUM(...) = 0.00 (genuine numeric zero). The only other
--                     order that day (order_id 369) is 'cancelled' (excluded).
-- =============================================================================

SET timezone = 'UTC';

BEGIN;

TRUNCATE TABLE order_items, orders, products, customers RESTART IDENTITY CASCADE;

-- ---------------------------------------------------------------------------
-- customers: 40
-- ---------------------------------------------------------------------------
INSERT INTO customers (customer_id, first_name, last_name, email, created_at)
SELECT g,
       'First' || g,
       'Last' || g,
       'customer' || g || '@example.com',
       date '2025-01-01' + (g || ' days')::interval
FROM generate_series(1, 40) AS g;

-- ---------------------------------------------------------------------------
-- products: 30, 7 categories, deterministic prices/stock
-- ---------------------------------------------------------------------------
INSERT INTO products (product_id, name, category, price, stock)
SELECT g,
       'Product ' || g,
       (ARRAY['Electronics','Books','Clothing','Home','Toys','Grocery','Sports'])
           [((g - 1) % 7) + 1],
       ((g * 7) % 191 + 9)::numeric + 0.99,        -- 9.99 .. 199.99
       (g * 3) % 100
FROM generate_series(1, 30) AS g;

-- ---------------------------------------------------------------------------
-- orders: 600, Jan..Nov 2026
--   month = ((g-1) % 11) + 1          -> Jan..Nov
--   day   = ((g*13) % 28) + 1         -> 1..28 (full spread, gcd(13,28)=1)
--   hour  = (g % 12) + 6               -> 6..17 (daytime; safe vs tz in UTC)
--   customer_id = ((g-1) % 40) + 1
--   currency = EUR for a subset EXCEPT October (October is all USD)
--   status:
--     * August (month 8) forced to pending/cancelled (no eligible sales)
--     * otherwise cycles pending/paid/shipped/completed/cancelled by g%5
-- ---------------------------------------------------------------------------
INSERT INTO orders (order_id, customer_id, order_date, currency, status)
SELECT g,
       ((g - 1) % 40) + 1,
       make_timestamptz(2026, ((g - 1) % 11) + 1, ((g * 13) % 28) + 1,
                        (g % 12) + 6, 0, 0),
       CASE
           WHEN (g % 17 = 0 AND ((g - 1) % 11) + 1 <> 10) THEN 'EUR'
           ELSE 'USD'
       END,
       CASE
           WHEN ((g - 1) % 11) + 1 = 8 THEN                       -- August: no eligible
               CASE WHEN (g % 2) = 0 THEN 'pending' ELSE 'cancelled' END
           WHEN (g % 5) = 0 THEN 'pending'
           WHEN (g % 5) = 1 THEN 'paid'
           WHEN (g % 5) = 2 THEN 'shipped'
           WHEN (g % 5) = 3 THEN 'completed'
           ELSE 'cancelled'
       END
FROM generate_series(1, 600) AS g;

-- ---------------------------------------------------------------------------
-- order_items: 1..4 per order, deterministic product/quantity/price snapshot.
--   order_id 61 is the genuine-zero scenario: all its line items are priced 0.00.
-- ---------------------------------------------------------------------------
INSERT INTO order_items (order_item_id, order_id, product_id, quantity, unit_price)
SELECT o.order_id * 10 + j,
       o.order_id,
       pc.pid,
       ((o.order_id * 3 + j * 5) % 5) + 1,
       CASE
           WHEN o.order_id = 61 THEN 0.00                         -- genuine-zero order
           ELSE pr.price                                         -- snapshot at order time
       END
FROM orders o
    CROSS JOIN LATERAL generate_series(1, (o.order_id % 4) + 1) AS j
    CROSS JOIN LATERAL (SELECT ((o.order_id + j * 3 - 1) % 30) + 1 AS pid) AS pc
    LEFT JOIN products pr ON pr.product_id = pc.pid;

COMMIT;
