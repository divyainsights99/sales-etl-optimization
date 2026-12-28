# Olist Sales Analytics: ETL Pipeline & SQL Optimization

Python ETL pipeline that loads the Olist Brazilian e-commerce dataset (9 CSV files, ~100K orders)
into a PostgreSQL star-style schema, followed by advanced SQL reports, query optimization and a Power BI dashboard.

**Status:** Day 1 complete (data exploration notebook + schema + ETL + data quality checks). Reports, optimization and dashboard coming next.

## Tech stack
Python (pandas, SQLAlchemy, psycopg2) | PostgreSQL | Power BI

## Project structure
```
data/                 <- put the 9 Olist CSV files here (not uploaded to GitHub)
notebooks/01_data_exploration.ipynb <- explore the raw data and decide the cleaning rules
notebooks/            <- 01_data_exploration.ipynb: profiling and cleaning decisions
etl/etl.py            <- Extract, Transform, Load
etl/quality_checks.py <- row-count and business-rule checks
sql/schema.sql        <- tables, keys, constraints
logs/                 <- etl.log
```

## Schema
`dim_geolocation`, `dim_customers`, `dim_sellers`, `dim_products` (dimensions)
`fact_orders`, `fact_order_items`, `fact_payments`, `fact_reviews` (facts)

## Workflow
1. Explore and decide cleaning rules in `notebooks/01_data_exploration.ipynb`
2. Apply those rules automatically in `etl/etl.py`
3. Verify with `etl/quality_checks.py`

## How to run
```bash
python -m venv .venv
.venv\Scripts\activate              # Windows  (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
copy .env.example .env              # then edit .env with your PostgreSQL password
# create an empty database named sales_db in pgAdmin (or: createdb sales_db)
python etl/etl.py
python etl/quality_checks.py
```

## Data cleaning decisions
| Issue in raw data | Decision |
|---|---|
| Geolocation has 1,000,163 rows but only 19,015 zip prefixes | One row per zip prefix (mean latitude/longitude, most common city/state) |
| 610 products have no category | Filled with `unknown` |
| 2 categories missing from the translation file | Added English names manually |
| `review_id` is not unique (814 repeats) | Primary key is `(review_id, order_id)` |
| Delivery dates empty for cancelled/undelivered orders | Kept as NULL (meaningful) |
| 775 orders have no items, 1 order has no payment | Kept; reported as warnings by the quality checks |

## Dataset
[Brazilian E-Commerce Public Dataset by Olist](https://www.kaggle.com/datasets/olistbr/brazilian-ecommerce) (CC BY-NC-SA 4.0)
