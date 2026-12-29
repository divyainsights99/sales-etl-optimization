"""
Runs every query in sql/reports.sql, prints the first rows and saves each result as a CSV in reports/.
    python etl/run_reports.py            -> run all queries
    python etl/run_reports.py 1 7        -> run only Q01 and Q07
"""
import re
import sys
from pathlib import Path

import pandas as pd
from sqlalchemy import text

sys.path.insert(0, str(Path(__file__).resolve().parent))
from etl import ROOT, get_engine  # noqa: E402

SQL_FILE = ROOT / "sql" / "reports.sql"
OUT_DIR = ROOT / "reports"
OUT_DIR.mkdir(exist_ok=True)


def split_queries(sql: str):
    """Split the file at every line that starts with '-- Qnn |'."""
    parts = re.split(r"(?m)^-- (Q\d+) \| (.*)$", sql)
    # parts = [preamble, id, title, body, id, title, body, ...]
    for i in range(1, len(parts), 3):
        yield parts[i], parts[i + 1].strip(), parts[i + 2].strip()


def main():
    wanted = {f"Q{int(a):02d}" for a in sys.argv[1:]}
    engine = get_engine()
    pd.set_option("display.width", 200, "display.max_columns", 20, "display.max_rows", 30)
    for qid, title, body in split_queries(SQL_FILE.read_text()):
        if wanted and qid not in wanted:
            continue
        df = pd.read_sql(text(body), engine)
        safe = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:40]
        df.to_csv(OUT_DIR / f"{qid}_{safe}.csv", index=False)
        print("=" * 100)
        print(f"{qid} | {title}  ({len(df)} rows)")
        print(df.head(12).to_string(index=False))
    print("\nDone. CSV files saved in:", OUT_DIR)


if __name__ == "__main__":
    main()
