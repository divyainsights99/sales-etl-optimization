-- =====================================================================
-- Olist Sales Analytics - Day 2: advanced reporting queries (PostgreSQL)
--
-- Rules used in every query (so numbers match across reports):
--   * Revenue = SUM(item price). Freight is NOT included.
--   * Only DELIVERED orders count as sales unless a query says otherwise.
--   * Growth/trend queries use full months only: Jan 2017 to Aug 2018.
--     (Sep 2016 to Dec 2016 and Sep/Oct 2018 have almost no orders.)
--   * "Late" = delivered DATE is after the estimated delivery DATE.
--   * Real people are counted with customer_unique_id, not customer_id.
--
-- Each query starts with "-- Qnn |" so etl/run_reports.py can run them one by one.
-- In pgAdmin: select ONE query and press F5 (F5 on the whole file shows only the last result).
-- =====================================================================


-- Q01 | Monthly revenue, orders, average order value and month-over-month growth
-- Business question: Is the business growing, and how fast month by month?
-- Techniques: CTE, GROUP BY, LAG window function
WITH monthly AS (
    SELECT DATE_TRUNC('month', o.purchase_ts)::date AS month,
           COUNT(DISTINCT o.order_id)               AS orders,
           SUM(i.price)                             AS revenue
    FROM fact_orders o
    JOIN fact_order_items i USING (order_id)
    WHERE o.order_status = 'delivered'
      AND o.purchase_ts >= '2017-01-01' AND o.purchase_ts < '2018-09-01'
    GROUP BY 1
)
SELECT month,
       orders,
       ROUND(revenue, 2)                    AS revenue,
       ROUND(revenue / orders, 2)           AS avg_order_value,
       ROUND(100.0 * (revenue - LAG(revenue) OVER (ORDER BY month))
             / NULLIF(LAG(revenue) OVER (ORDER BY month), 0), 1) AS mom_growth_pct
FROM monthly
ORDER BY month;


-- Q02 | Running (cumulative) revenue
-- Business question: How does total revenue build up over time?
-- Techniques: CTE, SUM() OVER (ORDER BY ...)
WITH monthly AS (
    SELECT DATE_TRUNC('month', o.purchase_ts)::date AS month, SUM(i.price) AS revenue
    FROM fact_orders o
    JOIN fact_order_items i USING (order_id)
    WHERE o.order_status = 'delivered'
      AND o.purchase_ts >= '2017-01-01' AND o.purchase_ts < '2018-09-01'
    GROUP BY 1
)
SELECT month,
       ROUND(revenue, 2)                                        AS revenue,
       ROUND(SUM(revenue) OVER (ORDER BY month), 2)             AS cumulative_revenue,
       ROUND(100.0 * SUM(revenue) OVER (ORDER BY month)
             / SUM(revenue) OVER (), 1)                         AS cumulative_pct_of_total
FROM monthly
ORDER BY month;


-- Q03 | Revenue by customer state with share of total
-- Business question: Which states bring the most revenue?
-- Techniques: JOIN, GROUP BY, SUM() OVER () for share of total
SELECT c.state,
       COUNT(DISTINCT o.order_id)                                AS orders,
       ROUND(SUM(i.price), 2)                                    AS revenue,
       ROUND(100.0 * SUM(i.price) / SUM(SUM(i.price)) OVER (), 1) AS revenue_share_pct
FROM fact_orders o
JOIN dim_customers c    USING (customer_id)
JOIN fact_order_items i USING (order_id)
WHERE o.order_status = 'delivered'
GROUP BY c.state
ORDER BY revenue DESC;


-- Q04 | Top 3 products in every category
-- Business question: Which products lead each category?
-- Techniques: CTE, DENSE_RANK() with PARTITION BY
WITH product_rev AS (
    SELECT p.category_name_english AS category,
           i.product_id,
           COUNT(*)      AS units_sold,
           SUM(i.price)  AS revenue
    FROM fact_order_items i
    JOIN fact_orders o   USING (order_id)
    JOIN dim_products p  USING (product_id)
    WHERE o.order_status = 'delivered'
    GROUP BY 1, 2
),
ranked AS (
    SELECT *, DENSE_RANK() OVER (PARTITION BY category ORDER BY revenue DESC) AS rank_in_category
    FROM product_rev
)
SELECT category, rank_in_category, product_id, units_sold, ROUND(revenue, 2) AS revenue
FROM ranked
WHERE rank_in_category <= 3
ORDER BY category, rank_in_category;


-- Q05 | Category Pareto analysis (the 80/20 rule)
-- Business question: How many categories produce 80 percent of the revenue?
-- Techniques: CTEs, cumulative SUM with a ROWS frame, CASE
WITH cat AS (
    SELECT p.category_name_english AS category, SUM(i.price) AS revenue
    FROM fact_order_items i
    JOIN fact_orders o  USING (order_id)
    JOIN dim_products p USING (product_id)
    WHERE o.order_status = 'delivered'
    GROUP BY 1
),
shares AS (
    SELECT category, revenue, revenue / SUM(revenue) OVER () AS share FROM cat
),
cum AS (
    SELECT *, SUM(share) OVER (ORDER BY revenue DESC
                               ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW) AS cum_share
    FROM shares
)
SELECT category,
       ROUND(revenue, 2)         AS revenue,
       ROUND(100 * share, 1)     AS share_pct,
       ROUND(100 * cum_share, 1) AS cumulative_share_pct,
       CASE WHEN cum_share - share < 0.80 THEN 'Top 80 percent group' ELSE 'Long tail' END AS pareto_group
FROM cum
ORDER BY revenue DESC;


-- Q06 | New (one-time) versus repeat customers
-- Business question: Do customers come back? How much revenue do repeat customers bring?
-- Techniques: CTE, COUNT DISTINCT on customer_unique_id, CASE, SUM() OVER ()
WITH cust AS (
    SELECT c.customer_unique_id,
           COUNT(DISTINCT o.order_id) AS orders,
           SUM(i.price)               AS revenue
    FROM fact_orders o
    JOIN dim_customers c    USING (customer_id)
    JOIN fact_order_items i USING (order_id)
    WHERE o.order_status = 'delivered'
    GROUP BY 1
)
SELECT CASE WHEN orders = 1 THEN 'One-time customer' ELSE 'Repeat customer' END AS customer_type,
       COUNT(*)                                                   AS customers,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1)         AS customers_pct,
       ROUND(SUM(revenue), 2)                                     AS revenue,
       ROUND(100.0 * SUM(revenue) / SUM(SUM(revenue)) OVER (), 1) AS revenue_pct
FROM cust
GROUP BY 1
ORDER BY customers DESC;


-- Q07 | RFM customer segmentation
-- Business question: Who are our best customers, and who is slipping away?
-- Techniques: CTEs, NTILE, CASE, date arithmetic
-- R = days since last purchase (score 4 = most recent), F = number of orders (1, 2, 3 or more),
-- M = total spend (score 4 = biggest spenders). Reference date = day after the last order in the data.
WITH base AS (
    SELECT c.customer_unique_id,
           MAX(o.purchase_ts)::date   AS last_purchase,
           COUNT(DISTINCT o.order_id) AS frequency,
           SUM(i.price)               AS monetary
    FROM fact_orders o
    JOIN dim_customers c    USING (customer_id)
    JOIN fact_order_items i USING (order_id)
    WHERE o.order_status = 'delivered'
    GROUP BY 1
),
scored AS (
    SELECT b.*,
           (SELECT MAX(last_purchase) FROM base) + 1 - b.last_purchase AS recency_days,
           NTILE(4) OVER (ORDER BY b.last_purchase ASC, b.customer_unique_id)  AS r_score,
           LEAST(b.frequency, 3)                         AS f_score,
           NTILE(4) OVER (ORDER BY b.monetary ASC, b.customer_unique_id)       AS m_score
    FROM base b
),
segmented AS (
    SELECT *,
           CASE
               WHEN f_score >= 2 AND r_score >= 3 THEN 'Champions'
               WHEN f_score >= 2                   THEN 'Repeat - slipping away'
               WHEN r_score >= 3 AND m_score >= 3  THEN 'New high-value'
               WHEN r_score >= 3                   THEN 'New low-value'
               WHEN m_score >= 3                   THEN 'Lost high-value'
               ELSE 'Lost low-value'
           END AS segment
    FROM scored
)
SELECT segment,
       COUNT(*)                               AS customers,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS customers_pct,
       ROUND(AVG(recency_days), 0)            AS avg_recency_days,
       ROUND(AVG(frequency), 2)               AS avg_orders,
       ROUND(AVG(monetary), 2)                AS avg_spend,
       ROUND(SUM(monetary), 2)                AS total_revenue
FROM segmented
GROUP BY segment
ORDER BY total_revenue DESC;


-- Q08 | Top 10 customers by lifetime value
-- Business question: Which individual customers have spent the most?
-- Techniques: JOINs, GROUP BY, ORDER BY with LIMIT
SELECT c.customer_unique_id,
       MAX(c.state)                AS state,
       COUNT(DISTINCT o.order_id)  AS orders,
       ROUND(SUM(i.price), 2)      AS lifetime_revenue,
       MIN(o.purchase_ts)::date    AS first_order,
       MAX(o.purchase_ts)::date    AS last_order
FROM fact_orders o
JOIN dim_customers c    USING (customer_id)
JOIN fact_order_items i USING (order_id)
WHERE o.order_status = 'delivered'
GROUP BY c.customer_unique_id
ORDER BY lifetime_revenue DESC
LIMIT 10;


-- Q09 | Delivery performance by state
-- Business question: In which states is delivery slow or often late?
-- Techniques: EXTRACT(EPOCH ...), boolean average, HAVING
SELECT c.state,
       COUNT(*)                                                        AS delivered_orders,
       ROUND(AVG(EXTRACT(EPOCH FROM (o.delivered_customer_ts - o.purchase_ts)) / 86400)::numeric, 1)
                                                                       AS avg_delivery_days,
       ROUND(100.0 * AVG((o.delivered_customer_ts::date > o.estimated_delivery_date::date)::int), 1)
                                                                       AS late_pct
FROM fact_orders o
JOIN dim_customers c USING (customer_id)
WHERE o.order_status = 'delivered' AND o.delivered_customer_ts IS NOT NULL
GROUP BY c.state
HAVING COUNT(*) >= 100
ORDER BY late_pct DESC;


-- Q10 | Monthly late-delivery rate
-- Business question: Is delivery performance getting better or worse over time?
-- Techniques: DATE_TRUNC, boolean average, LAG
WITH monthly AS (
    SELECT DATE_TRUNC('month', purchase_ts)::date AS month,
           COUNT(*) AS delivered_orders,
           100.0 * AVG((delivered_customer_ts::date > estimated_delivery_date::date)::int) AS late_pct
    FROM fact_orders
    WHERE order_status = 'delivered' AND delivered_customer_ts IS NOT NULL
      AND purchase_ts >= '2017-01-01' AND purchase_ts < '2018-09-01'
    GROUP BY 1
)
SELECT month, delivered_orders,
       ROUND(late_pct, 1) AS late_pct,
       ROUND(late_pct - LAG(late_pct) OVER (ORDER BY month), 1) AS change_vs_prev_month
FROM monthly
ORDER BY month;


-- Q11 | Order status breakdown
-- Business question: How many orders are delivered, cancelled or stuck?
-- Techniques: GROUP BY, SUM() OVER () for percentages
SELECT order_status,
       COUNT(*)                                          AS orders,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 2) AS pct_of_orders
FROM fact_orders
GROUP BY order_status
ORDER BY orders DESC;


-- Q12 | Does late delivery hurt review scores?
-- Business question: How much do delays reduce customer satisfaction?
-- Techniques: CTEs, order-level review average (avoids double counting), CASE buckets
WITH order_review AS (
    SELECT order_id, AVG(review_score) AS score
    FROM fact_reviews
    GROUP BY order_id
),
delivery AS (
    SELECT order_id,
           (delivered_customer_ts::date - estimated_delivery_date::date) AS days_vs_estimate
    FROM fact_orders
    WHERE order_status = 'delivered' AND delivered_customer_ts IS NOT NULL
)
SELECT CASE WHEN d.days_vs_estimate <= 0 THEN '1. On time or early'
            WHEN d.days_vs_estimate <= 3 THEN '2. 1-3 days late'
            WHEN d.days_vs_estimate <= 7 THEN '3. 4-7 days late'
            ELSE '4. 8+ days late' END                          AS delivery_bucket,
       COUNT(*)                                                 AS orders_with_review,
       ROUND(AVG(r.score)::numeric, 2)                          AS avg_review_score,
       ROUND(100.0 * AVG((r.score <= 2)::int), 1)               AS low_score_pct
FROM delivery d
JOIN order_review r USING (order_id)
GROUP BY 1
ORDER BY 1;


-- Q13 | Review score by product category
-- Business question: Which categories make customers happy or unhappy?
-- Techniques: CTE with DISTINCT order-category pairs, HAVING
WITH order_cat AS (
    SELECT DISTINCT i.order_id, p.category_name_english AS category
    FROM fact_order_items i
    JOIN dim_products p USING (product_id)
),
order_review AS (
    SELECT order_id, AVG(review_score) AS score FROM fact_reviews GROUP BY order_id
)
SELECT oc.category,
       COUNT(*)                          AS reviewed_orders,
       ROUND(AVG(r.score)::numeric, 2)   AS avg_review_score,
       ROUND(100.0 * AVG((r.score <= 2)::int), 1) AS low_score_pct
FROM order_cat oc
JOIN order_review r USING (order_id)
GROUP BY oc.category
HAVING COUNT(*) >= 200
ORDER BY avg_review_score ASC
LIMIT 15;


-- Q14 | Sellers with high volume but low ratings
-- Business question: Which busy sellers may hurt customer experience?
-- Techniques: CTEs, HAVING, comparison with the overall average
WITH seller_orders AS (
    SELECT DISTINCT i.seller_id, i.order_id
    FROM fact_order_items i
    JOIN fact_orders o USING (order_id)
    WHERE o.order_status = 'delivered'
),
order_review AS (
    SELECT order_id, AVG(review_score) AS score FROM fact_reviews GROUP BY order_id
)
SELECT so.seller_id,
       s.state,
       COUNT(*)                         AS delivered_orders,
       ROUND(AVG(r.score)::numeric, 2)  AS avg_review_score,
       ROUND((SELECT AVG(score) FROM order_review)::numeric, 2) AS overall_avg_score
FROM seller_orders so
JOIN order_review r USING (order_id)
JOIN dim_sellers s  USING (seller_id)
GROUP BY so.seller_id, s.state
HAVING COUNT(*) >= 100 AND AVG(r.score) < 3.5
ORDER BY avg_review_score ASC, delivered_orders DESC;


-- Q15 | Payment methods
-- Business question: How do customers pay, and how many installments do they use?
-- Techniques: GROUP BY, SUM() OVER (), AVG
-- Note: payment value includes freight, so totals are higher than item revenue.
SELECT payment_type,
       COUNT(DISTINCT order_id)                                   AS orders,
       ROUND(100.0 * COUNT(DISTINCT order_id)
             / SUM(COUNT(DISTINCT order_id)) OVER (), 1)          AS orders_pct_of_all_payment_types,
       ROUND(SUM(payment_value), 2)                               AS total_payment_value,
       ROUND(AVG(payment_installments), 1)                        AS avg_installments
FROM fact_payments
GROUP BY payment_type
ORDER BY total_payment_value DESC;
