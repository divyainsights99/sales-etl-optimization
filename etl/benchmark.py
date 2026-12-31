"""
Day 3: query optimization benchmark.

For each test query the script measures the execution time BEFORE and AFTER one optimization
(index, rewritten query or materialized view) using EXPLAIN ANALYZE, then saves the results.

    python etl/benchmark.py                 # test on your real data (schema public)
    python etl/benchmark.py --scale 10      # build a 10x copy of the data (schema bench) and test on it
    python etl/benchmark.py --reset         # remove all optimizations (indexes, materialized views)
    python etl/benchmark.py --cases B01,B04 # run only some test cases

Timing = median of several runs after warm-up runs (cache is warm). Results: reports/benchmark_x<scale>.csv and .md
The database name comes from your .env file (DB_NAME), so this works with any database name.
"""
import argparse
import re
import statistics
import sys
from pathlib import Path

import pandas as pd
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent))
from etl import ROOT, get_engine, log  # noqa: E402

# name -> (DDL, table it belongs to)
INDEXES = {
    "idx_orders_status_purchase": ("CREATE INDEX idx_orders_status_purchase ON fact_orders (order_status, purchase_ts)", "fact_orders"),
    "idx_orders_customer": ("CREATE INDEX idx_orders_customer ON fact_orders (customer_id)", "fact_orders"),
    "idx_customers_unique": ("CREATE INDEX idx_customers_unique ON dim_customers (customer_unique_id)", "dim_customers"),
    "idx_items_product": ("CREATE INDEX idx_items_product ON fact_order_items (product_id)", "fact_order_items"),
    "idx_items_seller": ("CREATE INDEX idx_items_seller ON fact_order_items (seller_id)", "fact_order_items"),
    "idx_reviews_order": ("CREATE INDEX idx_reviews_order ON fact_reviews (order_id)", "fact_reviews"),
}
MVS = {
    "mv_monthly_sales": ("CREATE MATERIALIZED VIEW mv_monthly_sales AS SELECT * FROM vw_monthly_sales", "mv_monthly_sales"),
    "mv_state_performance": ("CREATE MATERIALIZED VIEW mv_state_performance AS SELECT * FROM vw_state_performance", "mv_state_performance"),
}


# ------------------------------------------------------------------ helpers
def run(conn, sql):
    return conn.execute(text(sql))


def reset_optimizations(conn):
    for mv in MVS:
        run(conn, f"DROP MATERIALIZED VIEW IF EXISTS {mv}")
    for ix in INDEXES:
        run(conn, f"DROP INDEX IF EXISTS {ix}")


def apply_optimizations(conn, names):
    for n in names:
        ddl, table = {**INDEXES, **MVS}[n]
        run(conn, ddl)
        run(conn, f"ANALYZE {table}")


def measure(conn, sql, runs=7, warmup=2):
    """Median EXPLAIN ANALYZE execution time (ms) and the plan of the last run."""
    times, lines = [], []
    k = 0
    while k < warmup + runs:
        lines = [r[0] for r in run(conn, "EXPLAIN (ANALYZE, BUFFERS) " + sql).fetchall()]
        t = float(re.search(r"Execution Time: ([\d.]+) ms", "\n".join(lines)).group(1))
        if k >= warmup:
            times.append(t)
        elif k == warmup - 1 and t > 1500:   # very slow query: fewer runs
            runs = min(runs, 3)
        k += 1
    return statistics.median(times), lines


def scan_summary(lines):
    seen = []
    for line in lines:
        m = re.search(r"(Seq Scan|Index Only Scan|Index Scan|Bitmap Heap Scan) (?:using (\S+) )?on (\S+)", line)
        if m:
            item = f"{m.group(1)} on {m.group(3)}"
            if item not in seen:
                seen.append(item)
    return "; ".join(seen)


# ------------------------------------------------------- 10x test data builder
def build_scaled_schema(conn, scale):
    log.info("Building schema 'bench' with %dx copies of the data (synthetic: real rows repeated) ...", scale)
    run(conn, "DROP SCHEMA IF EXISTS bench CASCADE")
    run(conn, "CREATE SCHEMA bench")
    tables = ["dim_customers", "dim_products", "dim_sellers", "fact_orders", "fact_order_items", "fact_reviews"]
    for t in tables:
        run(conn, f"CREATE TABLE bench.{t} (LIKE public.{t} INCLUDING DEFAULTS INCLUDING CONSTRAINTS)")
    g = f"generate_series(1, {scale}) AS g"
    run(conn, f"""INSERT INTO bench.dim_customers
        SELECT customer_id || '_' || g, customer_unique_id || '_' || g, zip_code_prefix, city, state
        FROM public.dim_customers, {g}""")
    run(conn, f"""INSERT INTO bench.dim_sellers
        SELECT seller_id || '_' || g, zip_code_prefix, city, state FROM public.dim_sellers, {g}""")
    run(conn, f"""INSERT INTO bench.dim_products
        SELECT product_id || '_' || g, category_name, category_name_english, name_length, description_length,
               photos_qty, weight_g, length_cm, height_cm, width_cm FROM public.dim_products, {g}""")
    run(conn, f"""INSERT INTO bench.fact_orders
        SELECT order_id || '_' || g, customer_id || '_' || g, order_status, purchase_ts, approved_ts,
               delivered_carrier_ts, delivered_customer_ts, estimated_delivery_date FROM public.fact_orders, {g}""")
    run(conn, f"""INSERT INTO bench.fact_order_items
        SELECT order_id || '_' || g, order_item_id, product_id || '_' || g, seller_id || '_' || g,
               shipping_limit_ts, price, freight_value FROM public.fact_order_items, {g}""")
    run(conn, f"""INSERT INTO bench.fact_reviews
        SELECT review_id || '_' || g, order_id || '_' || g, review_score, comment_title, comment_message,
               review_created_ts, review_answered_ts FROM public.fact_reviews, {g}""")
    keys = {"dim_customers": "customer_id", "dim_products": "product_id", "dim_sellers": "seller_id",
            "fact_orders": "order_id", "fact_order_items": "order_id, order_item_id", "fact_reviews": "review_id, order_id"}
    for t, k in keys.items():        # same baseline as Day 1: primary keys only, no other indexes
        run(conn, f"ALTER TABLE bench.{t} ADD PRIMARY KEY ({k})")
        run(conn, f"ANALYZE bench.{t}")


# ---------------------------------------------------------------- test cases
def build_cases(p):
    base = ("SELECT SUM(i.price) FROM fact_orders o JOIN fact_order_items i USING (order_id) "
            "WHERE o.order_status = 'delivered' AND ")
    month_sql = base + "o.purchase_ts >= '2017-11-01' AND o.purchase_ts < '2017-12-01'"
    day_sql = base + "o.purchase_ts >= '2017-11-24' AND o.purchase_ts < '2017-11-25'"
    return [
        dict(id="B01", name="Revenue of one month (delivered orders)",
             technique="Composite index (order_status, purchase_ts); a month matches many rows, so the gain is small",
             before=month_sql, after=None, pre=[], setup=["idx_orders_status_purchase"]),
        dict(id="B02", name="Revenue of one day (delivered orders)",
             technique="Composite index (order_status, purchase_ts); a single day matches few rows",
             before=day_sql, after=None, pre=[], setup=["idx_orders_status_purchase"]),
        dict(id="B03", name="Revenue of one day, filter written with EXTRACT()",
             technique="Query rewrite: range filter instead of a function on the column (the index already exists)",
             before=base + ("EXTRACT(YEAR FROM o.purchase_ts) = 2017 AND EXTRACT(MONTH FROM o.purchase_ts) = 11 "
                            "AND EXTRACT(DAY FROM o.purchase_ts) = 24"),
             after=day_sql, pre=["idx_orders_status_purchase"], setup=[]),
        dict(id="B04", name="All orders of one customer (by customer_unique_id)",
             technique="Indexes on customer_unique_id and on orders.customer_id",
             before=("SELECT o.order_id, o.purchase_ts, o.order_status FROM dim_customers c "
                     f"JOIN fact_orders o USING (customer_id) WHERE c.customer_unique_id = '{p['customer']}'"),
             after=None, pre=[], setup=["idx_customers_unique", "idx_orders_customer"]),
        dict(id="B05", name="Reviews of one order",
             technique="Index on fact_reviews(order_id)",
             before=f"SELECT * FROM fact_reviews WHERE order_id = '{p['order']}'",
             after=None, pre=[], setup=["idx_reviews_order"]),
        dict(id="B06", name="Sales of the best-selling product",
             technique="Index on fact_order_items(product_id)",
             before=f"SELECT COUNT(*), SUM(price) FROM fact_order_items WHERE product_id = '{p['product']}'",
             after=None, pre=[], setup=["idx_items_product"]),
        dict(id="B07", name="Revenue and average review of the busiest seller",
             technique="Indexes on items(seller_id) and reviews(order_id)",
             before=("SELECT COUNT(DISTINCT i.order_id), SUM(i.price), AVG(r.review_score) FROM fact_order_items i "
                     "JOIN fact_orders o USING (order_id) LEFT JOIN fact_reviews r USING (order_id) "
                     f"WHERE i.seller_id = '{p['seller']}' AND o.order_status = 'delivered'"),
             after=None, pre=[], setup=["idx_items_seller", "idx_reviews_order"]),
        dict(id="B08", name="Late vs on-time delivery and review score (whole-table report)",
             technique="Index on fact_reviews(order_id); a full-table report, so little or no gain is expected",
             before=("WITH order_review AS (SELECT order_id, AVG(review_score) AS score FROM fact_reviews GROUP BY order_id) "
                     "SELECT CASE WHEN (o.delivered_customer_ts::date - o.estimated_delivery_date::date) <= 0 "
                     "THEN 'On time' ELSE 'Late' END AS bucket, COUNT(*), AVG(r.score) "
                     "FROM fact_orders o JOIN order_review r USING (order_id) "
                     "WHERE o.order_status = 'delivered' AND o.delivered_customer_ts IS NOT NULL GROUP BY 1"),
             after=None, pre=[], setup=["idx_reviews_order"]),
        dict(id="B09", name="Dashboard: monthly sales view",
             technique="Materialized view (result stored, refreshed on demand)",
             before="SELECT * FROM vw_monthly_sales", after="SELECT * FROM mv_monthly_sales",
             pre=[], setup=["mv_monthly_sales"]),
        dict(id="B10", name="Dashboard: state performance view",
             technique="Materialized view (result stored, refreshed on demand)",
             before="SELECT * FROM vw_state_performance", after="SELECT * FROM mv_state_performance",
             pre=[], setup=["mv_state_performance"]),
    ]


def pick_params(conn):
    one = lambda q: run(conn, q).scalar()
    return {
        "customer": one("SELECT c.customer_unique_id FROM dim_customers c JOIN fact_orders o USING (customer_id) "
                        "GROUP BY 1 ORDER BY COUNT(*) DESC, 1 LIMIT 1"),
        "product": one("SELECT product_id FROM fact_order_items GROUP BY 1 ORDER BY COUNT(*) DESC, 1 LIMIT 1"),
        "seller": one("SELECT seller_id FROM fact_order_items GROUP BY 1 ORDER BY COUNT(*) DESC, 1 LIMIT 1"),
        "order": one("SELECT order_id FROM fact_reviews ORDER BY md5(order_id) LIMIT 1"),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scale", type=int, default=1)
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--cases", default="")
    ap.add_argument("--runs", type=int, default=7)
    ap.add_argument("--build-only", action="store_true")
    a = ap.parse_args()

    engine = get_engine()
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        if a.reset:
            run(conn, "SET search_path TO public")
            reset_optimizations(conn)
            print("All optimization indexes and materialized views removed from schema public.")
            return
        schema = "public"
        if a.scale > 1:
            schema = "bench"
            if a.build_only or not conn.execute(text("SELECT to_regclass('bench.fact_orders')")).scalar():
                run(conn, "SET search_path TO public")
                build_scaled_schema(conn, a.scale)
            if a.build_only:
                print("Schema bench is ready.")
                return
        run(conn, f"SET search_path TO {schema}, public")
        if not conn.execute(text("SELECT to_regclass('vw_monthly_sales')")).scalar() or schema == "bench":
            run(conn, (ROOT / "sql" / "views.sql").read_text())
        n_orders = conn.execute(text("SELECT COUNT(*) FROM fact_orders")).scalar()
        n_items = conn.execute(text("SELECT COUNT(*) FROM fact_order_items")).scalar()
        log.info("Benchmark on schema '%s': %s orders, %s order items", schema, f"{n_orders:,}", f"{n_items:,}")

        reset_optimizations(conn)
        params = pick_params(conn)
        wanted = {c.strip().upper() for c in a.cases.split(",") if c.strip()}
        rows = []
        for case in build_cases(params):
            if wanted and case["id"] not in wanted:
                continue
            reset_optimizations(conn)
            apply_optimizations(conn, case["pre"])
            before_ms, before_plan = measure(conn, case["before"], runs=a.runs)
            apply_optimizations(conn, case["setup"])
            after_ms, after_plan = measure(conn, case["after"] or case["before"], runs=a.runs)
            same = None          # when the SQL changed, check that both versions return exactly the same result
            if case["after"]:
                r1 = sorted(str(tuple(r)) for r in run(conn, case["before"]).fetchall())
                r2 = sorted(str(tuple(r)) for r in run(conn, case["after"]).fetchall())
                same = r1 == r2
            rows.append({
                "case": case["id"], "query": case["name"], "technique": case["technique"],
                "before_ms": round(before_ms, 3), "after_ms": round(after_ms, 3),
                "speedup_x": round(before_ms / after_ms, 1) if after_ms else None,
                "faster_pct": round(100 * (before_ms - after_ms) / before_ms, 1), "same_result": same,
                "plan_before": scan_summary(before_plan), "plan_after": scan_summary(after_plan),
            })
            r = rows[-1]
            log.info("%s  %-58s %10.2f ms -> %10.2f ms  (%sx)", r["case"], r["query"][:58], r["before_ms"], r["after_ms"], r["speedup_x"])

        if schema == "public":   # leave your database in the final, optimized state (same as sql/optimization.sql)
            reset_optimizations(conn)
            apply_optimizations(conn, list(INDEXES) + list(MVS))
            log.info("Final optimized state applied to schema public (6 indexes, 2 materialized views)")

        df = pd.DataFrame(rows)
        out = ROOT / "reports"
        out.mkdir(exist_ok=True)
        tag = f"x{a.scale}" + (f"_{'_'.join(sorted(wanted)).lower()}" if wanted else "")
        df.to_csv(out / f"benchmark_{tag}.csv", index=False)
        md = [f"Benchmark on {n_orders:,} orders and {n_items:,} order items (schema {schema}). Median of {a.runs} runs, warm cache.", "",
              "| Case | Query | Technique | Before (ms) | After (ms) | Speedup |", "|---|---|---|---|---|---|"]
        for r in rows:
            sp = "over 1000x" if (r["speedup_x"] or 0) >= 1000 else f"{r['speedup_x']}x"
            md.append(f"| {r['case']} | {r['query']} | {r['technique']} | {r['before_ms']} | {r['after_ms']} | {sp} |")
        (out / f"benchmark_{tag}.md").write_text("\n".join(md) + "\n")
        print("\nSaved:", out / f"benchmark_{tag}.csv")


if __name__ == "__main__":
    main()
