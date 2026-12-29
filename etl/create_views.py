"""
Creates (or refreshes) the reporting views from sql/views.sql.
    python etl/create_views.py
Safe to re-run. Run it after etl.py has loaded the tables.
"""
import sys
from pathlib import Path

from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent))
from etl import ROOT, get_engine, log  # noqa: E402

VIEWS = ["vw_monthly_sales", "vw_order_details", "vw_state_performance",
         "vw_category_performance", "vw_customer_rfm"]


def main():
    engine = get_engine()
    sql = (ROOT / "sql" / "views.sql").read_text()
    with engine.begin() as conn:
        conn.execute(text(sql))
        log.info("Views created from views.sql")
        for v in VIEWS:
            n = conn.execute(text(f"SELECT COUNT(*) FROM {v}")).scalar()
            print(f"  {v:<26} {n:>8,} rows")


if __name__ == "__main__":
    main()
