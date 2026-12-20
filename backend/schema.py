"""Schema core: describe the columns of the sample table.

Self-contained module with a lambda-style ``handler(event, context)`` entry
point. ``server.py`` adapts HTTP requests to ``get_schema``.
"""

import json

from .storage import TABLE_NAME, get_connection


def get_schema() -> list[dict]:
    """Return [{"name": ..., "type": ...}, ...] for the sample table."""
    con = get_connection()
    try:
        rows = con.execute(f"PRAGMA table_info('{TABLE_NAME}')").fetchall()
        # PRAGMA table_info: cid, name, type, notnull, dflt_value, pk
        return [{"name": r[1], "type": r[2]} for r in rows]
    finally:
        con.close()


def handler(event, context=None):
    """Lambda-style entry point. event: {} -> {"columns": [...]}"""
    return {"columns": get_schema()}


def to_json() -> str:
    return json.dumps(get_schema())
