-- =====================================================================
-- Olist Sales Analytics - Day 3: performance optimizations (PostgreSQL)
-- Safe to re-run (IF NOT EXISTS). Run it in pgAdmin on your database, after reports and views exist.
-- Each item below was measured with EXPLAIN ANALYZE by etl/benchmark.py (see README, Day 3 results).
-- Day 1 created only primary keys. PostgreSQL indexes primary keys automatically,
-- but it does NOT index foreign-key columns, so lookups on those columns scanned the whole table.
-- =====================================================================

-- 1) Lookup indexes (the biggest wins: a full table scan becomes a direct index lookup)
CREATE INDEX IF NOT EXISTS idx_customers_unique ON dim_customers (customer_unique_id);   -- find a person's customer_ids
CREATE INDEX IF NOT EXISTS idx_orders_customer  ON fact_orders (customer_id);            -- find the orders of a customer
CREATE INDEX IF NOT EXISTS idx_reviews_order    ON fact_reviews (order_id);              -- PK is (review_id, order_id): order_id was not first
CREATE INDEX IF NOT EXISTS idx_items_product    ON fact_order_items (product_id);        -- sales of one product
CREATE INDEX IF NOT EXISTS idx_items_seller     ON fact_order_items (seller_id);         -- sales of one seller

-- 2) Date-range reports: status first (equality), then the date (range)
CREATE INDEX IF NOT EXISTS idx_orders_status_purchase ON fact_orders (order_status, purchase_ts);

-- 3) Materialized views: the result is stored, so dashboards read it instantly.
--    They do NOT update by themselves. Refresh after every new data load (command at the bottom).
CREATE MATERIALIZED VIEW IF NOT EXISTS mv_monthly_sales      AS SELECT * FROM vw_monthly_sales;
CREATE MATERIALIZED VIEW IF NOT EXISTS mv_state_performance  AS SELECT * FROM vw_state_performance;

-- 4) Refresh the planner statistics so PostgreSQL chooses the new indexes well
ANALYZE dim_customers;
ANALYZE fact_orders;
ANALYZE fact_reviews;
ANALYZE fact_order_items;

-- ---------------------------------------------------------------------
-- QUERY REWRITE RULE (no SQL object to create, just how to write filters)
--   Slow : WHERE EXTRACT(YEAR FROM purchase_ts) = 2017 AND EXTRACT(MONTH FROM purchase_ts) = 11
--          (a function on the column: the index cannot be used)
--   Fast : WHERE purchase_ts >= '2017-11-01' AND purchase_ts < '2017-12-01'
--          (a plain range: the index can be used, and the result is identical)
-- ---------------------------------------------------------------------

-- REFRESH after reloading data (run these two lines whenever the data changes):
--   REFRESH MATERIALIZED VIEW mv_monthly_sales;
--   REFRESH MATERIALIZED VIEW mv_state_performance;

-- UNDO everything (back to the Day 1 baseline), or use: python etl/benchmark.py --reset
--   DROP MATERIALIZED VIEW IF EXISTS mv_monthly_sales, mv_state_performance;
--   DROP INDEX IF EXISTS idx_customers_unique, idx_orders_customer, idx_reviews_order,
--                        idx_items_product, idx_items_seller, idx_orders_status_purchase;
