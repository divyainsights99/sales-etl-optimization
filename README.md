# Olist Sales Analytics: ETL Pipeline & SQL Optimization

Python ETL pipeline that loads the Olist Brazilian e-commerce dataset (9 CSV files, ~100K orders)
into a PostgreSQL star-style schema, followed by advanced SQL reports, query optimization and a Power BI dashboard.

**Status:** Day 1 complete (exploration notebook, schema, ETL, quality checks). Day 2 complete (15 advanced SQL reports, 5 Power BI views). Optimization and dashboard coming next.

## Tech stack
Python (pandas, SQLAlchemy, pg8000) | PostgreSQL | Power BI

## Project structure
```
data/                 <- put the 9 Olist CSV files here (not uploaded to GitHub)
notebooks/01_data_exploration.ipynb <- explore the raw data and decide the cleaning rules
notebooks/            <- 01_data_exploration.ipynb: profiling and cleaning decisions
etl/etl.py            <- Extract, Transform, Load
etl/quality_checks.py <- row-count and business-rule checks
sql/schema.sql        <- tables, keys, constraints
sql/reports.sql       <- 15 advanced reporting queries (Day 2)
sql/views.sql         <- 5 views for Power BI (Day 2)
etl/run_reports.py    <- runs every report and saves CSV files
etl/create_views.py   <- creates the views
reports/              <- CSV output of every report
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

## Day 2: advanced SQL reporting
15 queries in `sql/reports.sql`, each starting with the business question it answers.
Techniques: CTEs, window functions (`LAG`, `DENSE_RANK`, `NTILE`, running `SUM() OVER`), `CASE`, `HAVING`, conditional aggregation (`FILTER`).

| Area | Queries |
|---|---|
| Sales | Q01 monthly revenue and MoM growth, Q02 cumulative revenue, Q03 revenue by state, Q04 top 3 products per category, Q05 category Pareto (80/20) |
| Customers | Q06 new vs repeat customers, Q07 RFM segmentation, Q08 top 10 customers by lifetime value |
| Operations | Q09 delivery performance by state, Q10 monthly late-delivery rate, Q11 order status breakdown |
| Satisfaction | Q12 late delivery vs review score, Q13 review score by category, Q14 busy sellers with low ratings |
| Payments | Q15 payment methods and installments |

**Business rules used everywhere:** revenue = item price (freight excluded); only delivered orders count as sales; trend queries use full months only (Jan 2017 to Aug 2018); "late" = delivered date after estimated date; real people are counted with `customer_unique_id`.

### Key findings (all numbers in BRL, delivered orders)
- Revenue from Jan 2017 to Aug 2018 was about 13.18 million. The peak month was Nov 2017 (987,765, +52.4% vs October); December fell 26.5%.
- Sao Paulo (SP) brings 38.3% of revenue; SP, RJ and MG together bring 63.3%.
- 18 of 74 categories generate 80% of revenue.
- Only 3.0% of customers (2,801 of 93,358) ordered more than once, and they bring 5.5% of revenue. Retention is the biggest opportunity.
- Late delivery hurts reviews badly: average score 4.29 when on time or early, 1.70 when 8 or more days late (79.2% of those orders get a 1 or 2 star review).
- Delivery varies by state: Alagoas (AL) has 21.4% late orders and 24.5 days average delivery, against 4.5% and 8.8 days in SP.
- The late-delivery rate peaked at 19.0% in March 2018.
- 5 sellers with 100+ orders average below 3.5 stars; the lowest is 2.39 (107 orders) against an overall average of 4.09.
- Credit cards are used in 75.2% of orders, with 3.5 installments on average.

### How to run Day 2
```bash
python etl/create_views.py        # creates the 5 views
python etl/run_reports.py         # runs all 15 reports, saves CSVs in reports/
python etl/run_reports.py 1 7     # run only Q01 and Q07
```
In pgAdmin: open `sql/reports.sql` in the Query Tool, select ONE query and press F5.

## Troubleshooting
- `DLL load failed ... Application Control policy has blocked this file`: some Windows PCs block psycopg2's DLL.
  This project uses the pure-Python driver **pg8000**, which has no DLL. `etl.py` also falls back to it automatically.
- `password authentication failed`: check `DB_PASSWORD` in `.env`.
- `database "sales_db" does not exist`: create an empty `sales_db` in pgAdmin first.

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
