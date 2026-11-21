-- =============================================================================
-- schema.sql — E-commerce schema for the Text-to-SQL application (Phase 1)
-- =============================================================================
-- Target: PostgreSQL 16.
-- Run as: app_owner (it becomes the owner of the objects it creates, so the
--         seed script can TRUNCATE them).
-- Idempotent: uses CREATE ... IF NOT EXISTS, so re-running is safe and does not
--             destroy existing data. Data reset/reseed is handled by seed.sql.
--
-- Money is stored as NUMERIC(12,2). Currency is explicit on orders (default USD),
-- so answers never assume a currency unit.
-- =============================================================================

-- ---------------------------------------------------------------------------
-- customers
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS customers (
    customer_id BIGINT PRIMARY KEY,
    first_name  TEXT        NOT NULL,
    last_name   TEXT        NOT NULL,
    email       TEXT        NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT customers_email_uk UNIQUE (email)
);

-- ---------------------------------------------------------------------------
-- products
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS products (
    product_id BIGINT        PRIMARY KEY,
    name       TEXT          NOT NULL,
    category   TEXT          NOT NULL,
    price      NUMERIC(12,2) NOT NULL,
    stock      INTEGER       NOT NULL DEFAULT 0,
    CONSTRAINT products_price_chk CHECK (price >= 0),
    CONSTRAINT products_stock_chk CHECK (stock  >= 0)
);

-- ---------------------------------------------------------------------------
-- orders
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS orders (
    order_id    BIGINT        PRIMARY KEY,
    customer_id BIGINT        NOT NULL,
    order_date  TIMESTAMPTZ   NOT NULL,
    currency    TEXT          NOT NULL DEFAULT 'USD',
    status      TEXT          NOT NULL DEFAULT 'completed',
    CONSTRAINT orders_status_chk
        CHECK (status IN ('pending', 'paid', 'shipped', 'completed', 'cancelled')),
    CONSTRAINT orders_customer_fk
        FOREIGN KEY (customer_id) REFERENCES customers(customer_id)
);

-- ---------------------------------------------------------------------------
-- order_items
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS order_items (
    order_item_id BIGINT        PRIMARY KEY,
    order_id      BIGINT        NOT NULL,
    product_id    BIGINT        NOT NULL,
    quantity      INTEGER       NOT NULL,
    unit_price    NUMERIC(12,2) NOT NULL,
    CONSTRAINT order_items_quantity_chk CHECK (quantity   > 0),
    CONSTRAINT order_items_unit_price_chk CHECK (unit_price >= 0),
    CONSTRAINT order_items_order_fk
        FOREIGN KEY (order_id) REFERENCES orders(order_id),
    CONSTRAINT order_items_product_fk
        FOREIGN KEY (product_id) REFERENCES products(product_id)
);

-- ---------------------------------------------------------------------------
-- Indexes for join paths and the most common filters
-- ---------------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_orders_customer_id ON orders (customer_id);
CREATE INDEX IF NOT EXISTS idx_orders_order_date  ON orders (order_date);
CREATE INDEX IF NOT EXISTS idx_orders_status      ON orders (status);
CREATE INDEX IF NOT EXISTS idx_order_items_order_id   ON order_items (order_id);
CREATE INDEX IF NOT EXISTS idx_order_items_product_id ON order_items (product_id);
CREATE INDEX IF NOT EXISTS idx_products_category  ON products (category);

-- customers.email is covered by the UNIQUE constraint above (customers_email_uk).
