"""
Data quality checks. Run AFTER etl.py:
    python etl/quality_checks.py
Compares database row counts with the source CSV files and runs business-rule checks.
Exit code 0 = all hard checks passed, 1 = at least one FAILED.
"""
import sys
from pathlib import Path

import pandas as pd
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent))
from etl import DATA_DIR, get_engine  # noqa: E402


def csv_rows(name):
    return len(pd.read_csv(DATA_DIR / name))


def expected_counts():
    geo = pd.read_csv(DATA_DIR / "olist_geolocation_dataset.csv", usecols=["geolocation_zip_code_prefix"])
    return {
        "dim_geolocation": geo["geolocation_zip_code_prefix"].nunique(),   # deduped per zip prefix
        "dim_customers": csv_rows("olist_customers_dataset.csv"),
        "dim_sellers": csv_rows("olist_sellers_dataset.csv"),
        "dim_products": csv_rows("olist_products_dataset.csv"),
        "fact_orders": csv_rows("olist_orders_dataset.csv"),
        "fact_order_items": csv_rows("olist_order_items_dataset.csv"),
        "fact_payments": csv_rows("olist_order_payments_dataset.csv"),
        "fact_reviews": csv_rows("olist_order_reviews_dataset.csv"),
    }


# (description, SQL that returns the number of BAD rows, hard=True fails the run / False = warning)
RULES = [
    ("No negative item prices", "SELECT COUNT(*) FROM fact_order_items WHERE price < 0", True),
    ("No negative freight", "SELECT COUNT(*) FROM fact_order_items WHERE freight_value < 0", True),
    ("No negative payments", "SELECT COUNT(*) FROM fact_payments WHERE payment_value < 0", True),
    ("Review scores between 1 and 5", "SELECT COUNT(*) FROM fact_reviews WHERE review_score NOT BETWEEN 1 AND 5", True),
    ("Orders have a known customer",
     "SELECT COUNT(*) FROM fact_orders o LEFT JOIN dim_customers c USING (customer_id) WHERE c.customer_id IS NULL", True),
    ("Delivered orders have a delivery date",
     "SELECT COUNT(*) FROM fact_orders WHERE order_status='delivered' AND delivered_customer_ts IS NULL", False),
    ("Delivery date is not before purchase date",
     "SELECT COUNT(*) FROM fact_orders WHERE delivered_customer_ts < purchase_ts", False),
    ("Orders with no items (cancelled/unavailable are expected)",
     "SELECT COUNT(*) FROM fact_orders o WHERE NOT EXISTS (SELECT 1 FROM fact_order_items i WHERE i.order_id=o.order_id)", False),
    ("Orders with no payment record",
     "SELECT COUNT(*) FROM fact_orders o WHERE NOT EXISTS (SELECT 1 FROM fact_payments p WHERE p.order_id=o.order_id)", False),
    ("Payments with value 0",
     "SELECT COUNT(*) FROM fact_payments WHERE payment_value = 0", False),
]


def main():
    engine = get_engine()
    failed = 0
    print("\n== 1. Row counts: CSV vs database ==")
    with engine.connect() as conn:
        for table, exp in expected_counts().items():
            got = conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()
            ok = got == exp
            failed += not ok
            print(f"  [{'PASS' if ok else 'FAIL'}] {table:<18} expected {exp:>8,}  database {got:>8,}")

        print("\n== 2. Business rules ==")
        for desc, sql, hard in RULES:
            bad = conn.execute(text(sql)).scalar()
            if bad == 0:
                status = "PASS"
            elif hard:
                status, failed = "FAIL", failed + 1
            else:
                status = "WARN"
            print(f"  [{status}] {desc}: {bad:,} rows")

    print(f"\nResult: {'ALL HARD CHECKS PASSED' if not failed else str(failed) + ' CHECK(S) FAILED'}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
