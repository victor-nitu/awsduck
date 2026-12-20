"""Storage layer: DuckDB connection management.

Self-contained module: the pure core functions plus a lambda-style
``handler(event, context)`` entry point. ``server.py`` is only the local
HTTP adapter that calls into these cores.
"""

from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "app.db"
TABLE_NAME = "sample"


def get_connection() -> duckdb.DuckDBPyConnection:
    """Open the app database read-only. Raises if the db file is missing."""
    if not DB_PATH.exists():
        raise FileNotFoundError(
            f"{DB_PATH} does not exist; run `python3 setup.py` first"
        )
    return duckdb.connect(str(DB_PATH), read_only=True)


def handler(event, context=None):
    """Lambda-style entry point: report storage status.

    event: {"action": "status"} -> {"db_path": str, "exists": bool, "table": str}
    """
    return {
        "db_path": str(DB_PATH),
        "exists": DB_PATH.exists(),
        "table": TABLE_NAME,
    }
