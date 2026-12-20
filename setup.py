#!/usr/bin/env python3
"""Setup for awsduck.

Downloads the sample parquet file and optionally creates the DuckDB database.

Usage:
    python3 setup.py                  # download parquet if missing; create db if missing
    python3 setup.py --create-db      # always (re)create data/app.db from the sample parquet
    python3 setup.py --no-create-db   # never create the db; fail if it is missing
"""

import argparse
import sys
import urllib.request
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
PARQUET_URL = "https://www.timestored.com/data/sample/titanic.parquet"
PARQUET_PATH = DATA_DIR / "titanic.parquet"
DB_PATH = DATA_DIR / "app.db"
TABLE_NAME = "sample"


def download_parquet() -> Path:
    """Download the sample parquet into data/ if it is not already there."""
    if PARQUET_PATH.exists():
        print(f"parquet already present: {PARQUET_PATH}")
        return PARQUET_PATH
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    print(f"downloading {PARQUET_URL} -> {PARQUET_PATH}")
    urllib.request.urlretrieve(PARQUET_URL, PARQUET_PATH)
    return PARQUET_PATH


def create_db(parquet_path: Path, force: bool) -> None:
    """(Re)create the DuckDB database with the sample table ingested."""
    if DB_PATH.exists():
        if not force:
            print(f"db already present: {DB_PATH}")
            return
        DB_PATH.unlink()
        print(f"removed existing db: {DB_PATH}")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH))
    try:
        con.execute(
            f"CREATE TABLE {TABLE_NAME} AS SELECT * FROM read_parquet(?)",
            [str(parquet_path)],
        )
        count = con.execute(f"SELECT COUNT(*) FROM {TABLE_NAME}").fetchone()[0]
        print(f"created {DB_PATH} with table '{TABLE_NAME}' ({count} rows)")
    finally:
        con.close()


def main() -> int:
    parser = argparse.ArgumentParser(description="awsduck setup")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--create-db",
        action="store_true",
        help="always (re)create data/app.db from the sample parquet",
    )
    group.add_argument(
        "--no-create-db",
        action="store_true",
        help="never create the db; fail if data/app.db is missing",
    )
    args = parser.parse_args()

    parquet_path = download_parquet()

    if args.no_create_db:
        if not DB_PATH.exists():
            print(f"error: {DB_PATH} does not exist (--no-create-db)", file=sys.stderr)
            return 1
        print(f"db present: {DB_PATH}")
        return 0

    create_db(parquet_path, force=args.create_db)
    return 0


if __name__ == "__main__":
    sys.exit(main())
