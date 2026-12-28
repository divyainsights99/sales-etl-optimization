-- =====================================================================
-- Olist Sales Analytics - Day 1 schema (PostgreSQL)
-- Star-style design: dim_* = descriptive tables, fact_* = event tables
-- Re-runnable: drops and recreates everything.
--
-- NOTE FOR DAY 3 (optimization): only PRIMARY KEY / FOREIGN KEY constraints
-- are created here. PostgreSQL indexes primary keys automatically but NOT
-- foreign-key columns, so this is the "before" baseline for EXPLAIN ANALYZE.
-- =====================================================================

DROP TABLE IF EXISTS fact_reviews          CASCADE;
DROP TABLE IF EXISTS fact_payments         CASCADE;
DROP TABLE IF EXISTS fact_order_items      CASCADE;
DROP TABLE IF EXISTS fact_orders           CASCADE;
DROP TABLE IF EXISTS dim_products          CASCADE;
DROP TABLE IF EXISTS dim_sellers           CASCADE;
DROP TABLE IF EXISTS dim_customers         CASCADE;
DROP TABLE IF EXISTS dim_geolocation       CASCADE;

-- One row per zip-code prefix (raw file has ~1M rows, many duplicates)
CREATE TABLE dim_geolocation (
    zip_code_prefix  INTEGER          PRIMARY KEY,
    latitude         DOUBLE PRECISION NOT NULL,
    longitude        DOUBLE PRECISION NOT NULL,
    city             TEXT             NOT NULL,
    state            CHAR(2)          NOT NULL
);

CREATE TABLE dim_customers (
    customer_id         TEXT    PRIMARY KEY,   -- changes with every order
    customer_unique_id  TEXT    NOT NULL,      -- the real person (use for repeat-buyer analysis)
    zip_code_prefix     INTEGER NOT NULL,
    city                TEXT    NOT NULL,
    state               CHAR(2) NOT NULL
);

CREATE TABLE dim_sellers (
    seller_id        TEXT    PRIMARY KEY,
    zip_code_prefix  INTEGER NOT NULL,
    city             TEXT    NOT NULL,
    state            CHAR(2) NOT NULL
);

CREATE TABLE dim_products (
    product_id              TEXT    PRIMARY KEY,
    category_name           TEXT    NOT NULL,   -- Portuguese ('unknown' if missing)
    category_name_english   TEXT    NOT NULL,   -- English  ('unknown' if missing)
    name_length             INTEGER,
    description_length      INTEGER,
    photos_qty              INTEGER,
    weight_g                INTEGER,
    length_cm               INTEGER,
    height_cm               INTEGER,
    width_cm                INTEGER
);

CREATE TABLE fact_orders (
    order_id                   TEXT      PRIMARY KEY,
    customer_id                TEXT      NOT NULL REFERENCES dim_customers(customer_id),
    order_status               TEXT      NOT NULL,
    purchase_ts                TIMESTAMP NOT NULL,
    approved_ts                TIMESTAMP,          -- NULL is valid (e.g. cancelled orders)
    delivered_carrier_ts       TIMESTAMP,
    delivered_customer_ts      TIMESTAMP,
    estimated_delivery_date    TIMESTAMP NOT NULL
);

CREATE TABLE fact_order_items (
    order_id             TEXT             NOT NULL REFERENCES fact_orders(order_id),
    order_item_id        INTEGER          NOT NULL,      -- 1,2,3... within an order
    product_id           TEXT             NOT NULL REFERENCES dim_products(product_id),
    seller_id            TEXT             NOT NULL REFERENCES dim_sellers(seller_id),
    shipping_limit_ts    TIMESTAMP        NOT NULL,
    price                NUMERIC(10,2)    NOT NULL CHECK (price >= 0),
    freight_value        NUMERIC(10,2)    NOT NULL CHECK (freight_value >= 0),
    PRIMARY KEY (order_id, order_item_id)
);

CREATE TABLE fact_payments (
    order_id              TEXT          NOT NULL REFERENCES fact_orders(order_id),
    payment_sequential    INTEGER       NOT NULL,
    payment_type          TEXT          NOT NULL,
    payment_installments  INTEGER       NOT NULL,
    payment_value         NUMERIC(10,2) NOT NULL CHECK (payment_value >= 0),
    PRIMARY KEY (order_id, payment_sequential)
);

-- review_id alone is NOT unique in the raw data (814 repeats), so the key is (review_id, order_id)
CREATE TABLE fact_reviews (
    review_id           TEXT      NOT NULL,
    order_id            TEXT      NOT NULL REFERENCES fact_orders(order_id),
    review_score        SMALLINT  NOT NULL CHECK (review_score BETWEEN 1 AND 5),
    comment_title       TEXT,
    comment_message     TEXT,
    review_created_ts   TIMESTAMP NOT NULL,
    review_answered_ts  TIMESTAMP NOT NULL,
    PRIMARY KEY (review_id, order_id)
);
