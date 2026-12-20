# awsduck

Vanilla-stdlib Python backend + HTMX frontend with a browser-side DuckDB-WASM.

- **Backend**: stdlib `http.server` only; `duckdb` is the sole third-party
  dependency (storage layer). Modules are self-contained and expose
  `handler(event, context)` so they can be lifted into individual Lambdas.
- **Storage**: `data/app.db` (DuckDB file), table `sample`, opened read-only.
- **Frontend**: HTMX + duckdb-wasm, bundled with esbuild via npm. No framework.

## Setup

Python dependencies are managed with [uv](https://docs.astral.sh/uv/) (`pyproject.toml` + `uv.lock`).

```bash
uv sync                          # create .venv and install deps
uv run python3 setup.py                 # download sample parquet; create db if missing
uv run python3 setup.py --create-db     # force (re)create data/app.db from the sample parquet
uv run python3 setup.py --no-create-db  # never create the db; fail if missing
```

## Frontend build

```bash
cd frontend
npm install
npm run build     # esbuild -> static/bundle.js, copies duckdb-wasm assets -> static/duckdb/
```

## Run

```bash
make run    # or: uv run python3 -m backend.server  ->  http://127.0.0.1:8000
```

## API

| Route | Method | Description |
|---|---|---|
| `/api/schema` | GET | JSON column list of `sample` (HTML fragment when `HX-Request` header present) |
| `/api/sql` | POST | Body = raw SQL, executed read-only; returns result as parquet bytes. 400 + error text on bad SQL |

## How querying works

1. Page load fetches only the schema via HTMX.
2. **Run on server** sends the SQL to `POST /api/sql`; the parquet result is
   registered in duckdb-wasm as table `result` and rendered (max 500 rows).
3. **Run on client** executes SQL against `result` inside duckdb-wasm and
   replaces the displayed table (the `result` table itself is untouched).
