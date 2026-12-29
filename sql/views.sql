-- =====================================================================
-- Olist Sales Analytics - Day 2: reporting views for Power BI
-- A view is a saved query. Power BI connects to these 5 views instead of the raw tables.
-- Same rules as reports.sql: revenue = item price, delivered orders only (unless stated),
-- late = delivered DATE after estimated DATE, people = customer_unique_id.
-- Re-runnable: CREATE OR REPLACE VIEW.
-- =====================================================================

-- 1) Monthly sales (full months only: Jan 2017 to Aug 2018)
CREATE OR REPLACE VIEW vw_monthly_sales AS
WITH monthly AS (
    SELECT DATE_TRUNC('month', o.purchase_ts)::date AS month,
           COUNT(DISTINCT o.order_id) AS orders,
           SUM(i.price)               AS revenue
    FROM fact_orders o
    JOIN fact_order_items i USING (order_id)
    WHERE o.order_status = 'delivered'
      AND o.purchase_ts >= '2017-01-01' AND o.purchase_ts < '2018-09-01'
    GROUP BY 1
)
SELECT month,
       orders,
       ROUND(revenue, 2)          AS revenue,
       ROUND(revenue / orders, 2) AS avg_order_value,
       ROUND(100.0 * (revenue - LAG(revenue) OVER (ORDER BY month))
             / NULLIF(LAG(revenue) OVER (ORDER BY month), 0), 1) AS mom_growth_pct,
       ROUND(SUM(revenue) OVER (ORDER BY month), 2) AS cumulative_revenue
FROM monthly;


-- 2) Order details: one row per order (use this for slicers and drill-through)
CREATE OR REPLACE VIEW vw_order_details AS
WITH items AS (
    SELECT order_id, COUNT(*) AS items, SUM(price) AS revenue, SUM(freight_value) AS freight
    FROM fact_order_items
    GROUP BY order_id
),
reviews AS (
    SELECT order_id, AVG(review_score) AS review_score
    FROM fact_reviews
    GROUP BY order_id
)
SELECT o.order_id,
       o.order_status,
       o.purchase_ts,
       DATE_TRUNC('month', o.purchase_ts)::date AS purchase_month,
       c.customer_unique_id,
       c.state                                  AS customer_state,
       COALESCE(i.items, 0)                     AS items,
       COALESCE(i.revenue, 0)                   AS revenue,
       COALESCE(i.freight, 0)                   AS freight,
       ROUND((EXTRACT(EPOCH FROM (o.delivered_customer_ts - o.purchase_ts)) / 86400)::numeric, 1) AS delivery_days,
       (o.delivered_customer_ts::date - o.estimated_delivery_date::date) AS days_vs_estimate,
       CASE WHEN o.delivered_customer_ts IS NULL THEN 'Not delivered'
            WHEN o.delivered_customer_ts::date <= o.estimated_delivery_date::date THEN 'On time or early'
            WHEN o.delivered_customer_ts::date - o.estimated_delivery_date::date <= 3 THEN '1-3 days late'
            WHEN o.delivered_customer_ts::date - o.estimated_delivery_date::date <= 7 THEN '4-7 days late'
            ELSE '8+ days late' END             AS delivery_bucket,
       ROUND(r.review_score::numeric, 1)        AS review_score
FROM fact_orders o
JOIN dim_customers c USING (customer_id)
LEFT JOIN items i    USING (order_id)
LEFT JOIN reviews r  USING (order_id);


-- 3) State performance: revenue, delivery speed, late rate, review score
CREATE OR REPLACE VIEW vw_state_performance AS
SELECT customer_state AS state,
       COUNT(*) FILTER (WHERE order_status = 'delivered')                       AS delivered_orders,
       ROUND(SUM(revenue) FILTER (WHERE order_status = 'delivered'), 2)         AS revenue,
       ROUND(AVG(delivery_days) FILTER (WHERE order_status = 'delivered'), 1)   AS avg_delivery_days,
       ROUND(100.0 * AVG((days_vs_estimate > 0)::int)
             FILTER (WHERE order_status = 'delivered' AND days_vs_estimate IS NOT NULL), 1) AS late_pct,
       ROUND(AVG(review_score) FILTER (WHERE order_status = 'delivered'), 2)    AS avg_review_score
FROM vw_order_details
GROUP BY customer_state;


-- 4) Category performance: revenue, units and review score
CREATE OR REPLACE VIEW vw_category_performance AS
WITH cat_sales AS (
    SELECT p.category_name_english AS category,
           COUNT(DISTINCT o.order_id) AS orders,
           COUNT(*)                   AS units_sold,
           SUM(i.price)               AS revenue
    FROM fact_order_items i
    JOIN fact_orders o  USING (order_id)
    JOIN dim_products p USING (product_id)
    WHERE o.order_status = 'delivered'
    GROUP BY 1
),
order_cat AS (
    SELECT DISTINCT i.order_id, p.category_name_english AS category
    FROM fact_order_items i
    JOIN dim_products p USING (product_id)
),
cat_reviews AS (
    SELECT oc.category, AVG(r.review_score) AS avg_review_score
    FROM order_cat oc
    JOIN fact_reviews r USING (order_id)
    GROUP BY oc.category
)
SELECT s.category, s.orders, s.units_sold,
       ROUND(s.revenue, 2)                                   AS revenue,
       ROUND(100.0 * s.revenue / SUM(s.revenue) OVER (), 1)  AS revenue_share_pct,
       ROUND(r.avg_review_score::numeric, 2)                 AS avg_review_score
FROM cat_sales s
LEFT JOIN cat_reviews r USING (category);


-- 5) Customer RFM segments: one row per real customer
CREATE OR REPLACE VIEW vw_customer_rfm AS
WITH base AS (
    SELECT c.customer_unique_id,
           MAX(c.state)               AS state,
           MAX(o.purchase_ts)::date   AS last_purchase,
           COUNT(DISTINCT o.order_id) AS frequency,
           SUM(i.price)               AS monetary
    FROM fact_orders o
    JOIN dim_customers c    USING (customer_id)
    JOIN fact_order_items i USING (order_id)
    WHERE o.order_status = 'delivered'
    GROUP BY c.customer_unique_id
),
scored AS (
    SELECT b.*,
           (SELECT MAX(last_purchase) FROM base) + 1 - b.last_purchase AS recency_days,
           NTILE(4) OVER (ORDER BY b.last_purchase ASC, b.customer_unique_id) AS r_score,
           LEAST(b.frequency, 3)                                              AS f_score,
           NTILE(4) OVER (ORDER BY b.monetary ASC, b.customer_unique_id)      AS m_score
    FROM base b
)
SELECT customer_unique_id, state, last_purchase, recency_days, frequency,
       ROUND(monetary, 2) AS monetary, r_score, f_score, m_score,
       CASE
           WHEN f_score >= 2 AND r_score >= 3 THEN 'Champions'
           WHEN f_score >= 2                   THEN 'Repeat - slipping away'
           WHEN r_score >= 3 AND m_score >= 3  THEN 'New high-value'
           WHEN r_score >= 3                   THEN 'New low-value'
           WHEN m_score >= 3                   THEN 'Lost high-value'
           ELSE 'Lost low-value'
       END AS segment
FROM scored;
