"""
Olist ETL pipeline: CSV files -> cleaned DataFrames -> PostgreSQL (star-style schema).

Run from the project root:
    python etl/etl.py

Settings come from environment variables or a .env file (see .env.example):
    DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD, DATA_DIR
Safe to re-run: schema.sql drops and recreates all tables each time.
"""
import io
import logging
import os
import sys
import time
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL

ROOT = Path(__file__).resolve().parent.parent

try:  # optional: read .env if python-dotenv is installed
    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
except ImportError:
    pass

DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))
SCHEMA_FILE = ROOT / "sql" / "schema.sql"
LOG_DIR = ROOT / "logs"
LOG_DIR.mkdir(exist_ok=True)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-7s | %(message)s",
    handlers=[logging.FileHandler(LOG_DIR / "etl.log"), logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("etl")

# Two categories in products.csv have no row in the translation file.
EXTRA_TRANSLATIONS = {
    "pc_gamer": "pc_gamer",
    "portateis_cozinha_e_preparadores_de_alimentos": "portable_kitchen_food_preparers",
}


def pick_driver() -> str:
    """Use psycopg2 if it works, otherwise the pure-Python pg8000 driver.
    (On some Windows PCs, Application Control blocks psycopg2's DLL file;
    pg8000 has no DLL, so it is never blocked.)  Force one with DB_DRIVER=pg8000."""
    forced = os.getenv("DB_DRIVER", "").lower()
    if forced in ("psycopg2", "pg8000"):
        return forced
    try:
        import psycopg2  # noqa: F401
        return "psycopg2"
    except ImportError:
        log.warning("psycopg2 could not be loaded, using pg8000 instead")
        return "pg8000"


def get_engine():
    driver = pick_driver()
    url = URL.create(
        f"postgresql+{driver}",
        username=os.getenv("DB_USER", "postgres"),
        password=os.getenv("DB_PASSWORD", ""),
        host=os.getenv("DB_HOST", "localhost"),
        port=int(os.getenv("DB_PORT", "5432")),
        database=os.getenv("DB_NAME", "sales_db"),
    )
    engine = create_engine(url)
    engine.driver_name = driver
    return engine


# ----------------------------------------------------------------- EXTRACT
def read_csv(name: str, **kwargs) -> pd.DataFrame:
    path = DATA_DIR / name
    if not path.exists():
        raise FileNotFoundError(f"Missing file: {path}. Put the Olist CSVs in the data/ folder.")
    df = pd.read_csv(path, **kwargs)
    log.info("Extracted %-45s %9d rows", name, len(df))
    return df


def extract() -> dict:
    return {
        "customers": read_csv("olist_customers_dataset.csv"),
        "geolocation": read_csv("olist_geolocation_dataset.csv"),
        "items": read_csv("olist_order_items_dataset.csv"),
        "payments": read_csv("olist_order_payments_dataset.csv"),
        "reviews": read_csv("olist_order_reviews_dataset.csv"),
        "orders": read_csv("olist_orders_dataset.csv"),
        "products": read_csv("olist_products_dataset.csv"),
        "sellers": read_csv("olist_sellers_dataset.csv"),
        "translation": read_csv("product_category_name_translation.csv"),
    }


# --------------------------------------------------------------- TRANSFORM
def _mode(s: pd.Series):
    return s.mode().iat[0]


def transform(raw: dict) -> dict:
    out = {}

    # --- geolocation: ~1M rows -> one row per zip prefix
    g = raw["geolocation"]
    dim_geo = (
        g.groupby("geolocation_zip_code_prefix")
        .agg(latitude=("geolocation_lat", "mean"), longitude=("geolocation_lng", "mean"),
             city=("geolocation_city", _mode), state=("geolocation_state", _mode))
        .reset_index()
        .rename(columns={"geolocation_zip_code_prefix": "zip_code_prefix"})
    )
    log.info("geolocation: %d rows -> %d (one per zip prefix, mean lat/lng)", len(g), len(dim_geo))
    out["dim_geolocation"] = dim_geo

    # --- customers / sellers: rename only
    out["dim_customers"] = raw["customers"].rename(columns={
        "customer_zip_code_prefix": "zip_code_prefix", "customer_city": "city", "customer_state": "state"})
    out["dim_sellers"] = raw["sellers"].rename(columns={
        "seller_zip_code_prefix": "zip_code_prefix", "seller_city": "city", "seller_state": "state"})

    # --- products: add English category, fill missing with 'unknown'
    tr = dict(zip(raw["translation"].product_category_name,
                  raw["translation"].product_category_name_english))
    tr.update(EXTRA_TRANSLATIONS)
    p = raw["products"].copy()
    n_missing = p["product_category_name"].isna().sum()
    p["category_name"] = p["product_category_name"].fillna("unknown")
    p["category_name_english"] = p["category_name"].map(tr).fillna("unknown")
    log.info("products: %d with missing category filled with 'unknown'", n_missing)
    p = p.rename(columns={
        "product_name_lenght": "name_length",            # typo is in the original file
        "product_description_lenght": "description_length",
        "product_photos_qty": "photos_qty", "product_weight_g": "weight_g",
        "product_length_cm": "length_cm", "product_height_cm": "height_cm",
        "product_width_cm": "width_cm"})
    int_cols = ["name_length", "description_length", "photos_qty",
                "weight_g", "length_cm", "height_cm", "width_cm"]
    p[int_cols] = p[int_cols].round().astype("Int64")      # nullable ints
    out["dim_products"] = p[["product_id", "category_name", "category_name_english"] + int_cols]

    # --- orders: parse timestamps
    o = raw["orders"].rename(columns={
        "order_purchase_timestamp": "purchase_ts", "order_approved_at": "approved_ts",
        "order_delivered_carrier_date": "delivered_carrier_ts",
        "order_delivered_customer_date": "delivered_customer_ts",
        "order_estimated_delivery_date": "estimated_delivery_date"}).copy()
    for c in ["purchase_ts", "approved_ts", "delivered_carrier_ts",
              "delivered_customer_ts", "estimated_delivery_date"]:
        o[c] = pd.to_datetime(o[c])
    out["fact_orders"] = o

    # --- order items
    it = raw["items"].rename(columns={"shipping_limit_date": "shipping_limit_ts"}).copy()
    it["shipping_limit_ts"] = pd.to_datetime(it["shipping_limit_ts"])
    out["fact_order_items"] = it

    # --- payments
    out["fact_payments"] = raw["payments"]

    # --- reviews: parse timestamps; key is (review_id, order_id)
    r = raw["reviews"].rename(columns={
        "review_comment_title": "comment_title", "review_comment_message": "comment_message",
        "review_creation_date": "review_created_ts",
        "review_answer_timestamp": "review_answered_ts"}).copy()
    r["review_created_ts"] = pd.to_datetime(r["review_created_ts"])
    r["review_answered_ts"] = pd.to_datetime(r["review_answered_ts"])
    dups = r.duplicated(["review_id", "order_id"]).sum()
    if dups:
        log.warning("reviews: dropping %d duplicate (review_id, order_id) rows", dups)
        r = r.drop_duplicates(["review_id", "order_id"])
    out["fact_reviews"] = r

    return out


# -------------------------------------------------------------------- LOAD
def run_schema(engine):
    sql = SCHEMA_FILE.read_text()
    with engine.begin() as conn:
        conn.execute(text(sql))
    log.info("Schema created from %s", SCHEMA_FILE.name)


def copy_df(engine, table: str, df: pd.DataFrame):
    """Fast bulk load with PostgreSQL COPY (much faster than row-by-row INSERT)."""
    buf = io.StringIO()
    df.to_csv(buf, index=False, header=False, na_rep="\\N")
    data = buf.getvalue()
    cols = ", ".join(df.columns)
    copy_sql = f"COPY {table} ({cols}) FROM STDIN WITH (FORMAT csv, NULL '\\N')"
    raw_conn = engine.raw_connection()
    try:
        cur = raw_conn.cursor()
        if engine.driver_name == "pg8000":
            cur.execute(copy_sql, stream=io.BytesIO(data.encode("utf-8")))
        else:
            cur.copy_expert(copy_sql, io.StringIO(data))
        raw_conn.commit()
    except Exception:
        raw_conn.rollback()
        raise
    finally:
        raw_conn.close()


# Parents must load before children (foreign keys)
LOAD_ORDER = ["dim_geolocation", "dim_customers", "dim_sellers", "dim_products",
              "fact_orders", "fact_order_items", "fact_payments", "fact_reviews"]


def load(engine, tables: dict):
    for name in LOAD_ORDER:
        df = tables[name]
        t0 = time.time()
        copy_df(engine, name, df)
        log.info("Loaded    %-18s %9d rows in %.1fs", name, len(df), time.time() - t0)


def main():
    t0 = time.time()
    log.info("=== ETL started ===")
    try:
        engine = get_engine()
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        log.info("Connected to PostgreSQL database '%s'", engine.url.database)
        raw = extract()
        tables = transform(raw)
        run_schema(engine)
        load(engine, tables)
    except Exception:
        log.exception("ETL FAILED")
        sys.exit(1)
    log.info("=== ETL finished OK in %.1fs ===", time.time() - t0)


if __name__ == "__main__":
    main()
