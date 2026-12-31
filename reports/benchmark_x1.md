Benchmark on 99,441 orders and 112,650 order items (schema public). Median of 7 runs, warm cache.

| Case | Query | Technique | Before (ms) | After (ms) | Speedup |
|---|---|---|---|---|---|
| B01 | Revenue of one month (delivered orders) | Composite index (order_status, purchase_ts); a month matches many rows, so the gain is small | 246.16 | 53.822 | 4.6x |
| B02 | Revenue of one day (delivered orders) | Composite index (order_status, purchase_ts); a single day matches few rows | 230.374 | 48.953 | 4.7x |
| B03 | Revenue of one day, filter written with EXTRACT() | Query rewrite: range filter instead of a function on the column (the index already exists) | 224.473 | 57.513 | 3.9x |
| B04 | All orders of one customer (by customer_unique_id) | Indexes on customer_unique_id and on orders.customer_id | 53.698 | 0.261 | 205.7x |
| B05 | Reviews of one order | Index on fact_reviews(order_id) | 19.565 | 0.02 | 978.2x |
| B06 | Sales of the best-selling product | Index on fact_order_items(product_id) | 18.965 | 0.613 | 30.9x |
| B07 | Revenue and average review of the busiest seller | Indexes on items(seller_id) and reviews(order_id) | 310.378 | 241.407 | 1.3x |
| B08 | Late vs on-time delivery and review score (whole-table report) | Index on fact_reviews(order_id); a full-table report, so little or no gain is expected | 835.134 | 959.636 | 0.9x |
| B09 | Dashboard: monthly sales view | Materialized view (result stored, refreshed on demand) | 1833.399 | 0.013 | over 1000x |
| B10 | Dashboard: state performance view | Materialized view (result stored, refreshed on demand) | 1775.98 | 0.038 | over 1000x |
