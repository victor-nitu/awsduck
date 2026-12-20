"""Query core: run a raw SQL string read-only and return the result as parquet bytes.

Self-contained module with a lambda-style ``handler(event, context)`` entry
point. ``server.py`` adapts HTTP requests to ``run_query``.
"""

import os
import tempfile

from .storage import get_connection


def run_query(sql: str) -> bytes:
    """Execute ``sql`` as a normal query against the app db (read-only) and
    return the result set as parquet bytes.

    The SQL runs as a regular statement (materialized into a temp table, which
    read-only connections allow); COPY is only used internally to export that
    result. Raises duckdb.Error (or ValueError) on invalid SQL.
    """
    if not sql or not sql.strip():
        raise ValueError("empty SQL query")
    sql = sql.strip().rstrip(";").strip()
    con = get_connection()
    try:
        con.execute(f"CREATE OR REPLACE TEMP TABLE __awsduck_result AS {sql}")
        fd, tmp = tempfile.mkstemp(suffix=".parquet")
        os.close(fd)
        try:
            con.execute(f"COPY (SELECT * FROM __awsduck_result) TO '{tmp}' (FORMAT PARQUET)")
            with open(tmp, "rb") as f:
                return f.read()
        finally:
            os.unlink(tmp)
    finally:
        con.close()


def handler(event, context=None):
    """Lambda-style entry point.

    event: {"sql": "<raw sql>"} -> {"parquet_base64": ...} or raises on bad SQL.
    """
    import base64

    data = run_query(event["sql"])
    return {"parquet_base64": base64.b64encode(data).decode("ascii")}
