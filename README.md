# awsduck

Vanilla-stdlib Python backend + HTMX frontend with a browser-side DuckDB-WASM.

- **Backend**: stdlib `http.server` only; `duckdb` is the sole third-party
  dependency (storage layer). Modules are self-contained and expose
  `handler(event, context)` so they can be lifted into individual Lambdas.
- **Storage**: `data/app.db` (DuckDB file), table `sample`, opened read-only.
- **Uploads**: local `uploads/` by default, or direct browser upload to S3-compatible
  object storage through a two-hour presigned PUT URL. Uploads are stored as files;
  they are not added to the `sample` table yet.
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
| `/api/uploads` | GET | Lists filenames, base names and numeric revisions |
| `/api/uploads/<name>` | GET | Streams local bytes or redirects to a signed S3 GET URL valid for 10 minutes |
| `/api/uploads/prepare` | POST | JSON `{ "name": "file.csv" }`; chooses a free revision and returns an upload URL and headers |
| `/api/uploads/<name>` | PUT | Local mode only; streams a file to `uploads/` with exclusive creation |

## File uploads

Choose a file and click **Preview upload**. UTF-8 text files show their first five
lines; Parquet files show their first five rows using the existing DuckDB WASM
runtime. Confirm in the dialog to start the upload. A progress bar reports bytes
sent. When a name exists, the next upload is named `file+1.csv`, then
`file+2.csv`, and so on. A collision during upload is retried with a new revision.

Local storage is the default. Set `AWSDUCK_UPLOAD_DIR` to change the destination.
The directory is created as needed and is ignored by Git when it is `uploads/`.

For S3-compatible storage, set these environment variables on the **server**:

| Variable | Purpose |
|---|---|
| `AWSDUCK_STORAGE=s3` | Select S3 mode |
| `AWSDUCK_S3_ENDPOINT` | HTTP(S) origin, such as `https://objects.example.com` (path-style bucket URLs) |
| `AWSDUCK_S3_BUCKET` | Bucket name |
| `AWSDUCK_S3_REGION` | Signing region; defaults to `us-east-1` |
| `AWSDUCK_S3_PREFIX` | Object prefix; defaults to `uploads/` |
| `AWS_ACCESS_KEY_ID` | Server-side access key |
| `AWS_SECRET_ACCESS_KEY` | Server-side secret key |
| `AWS_SESSION_TOKEN` | Optional session token |

The signing secret stays on the server. The server needs `ListBucket` for the configured
prefix and both `PutObject` and `GetObject` for its objects. The bucket must allow browser CORS from
the app origin for `GET` and `PUT`, including the `If-None-Match` and `Content-Type`
request headers. The browser sends `If-None-Match: *` to prevent an existing
revision from being overwritten. The S3-compatible service must support this
conditional PUT behavior. Presigned URLs expire after 7200 seconds.

## Query an upload

Choose a revision under **Uploaded files** and click **Load into DuckDB**.
The browser downloads the entire file into memory, infers its schema and
shows up to 500 rows. Use **Run on client** with SQL such as
`SELECT count(*) FROM uploaded`. Loading another revision replaces
`uploaded` and preserves custom SQL and the separate server result table.
Reloading the page clears both browser tables.

DuckDB reads Parquet, JSON, JSONL and NDJSON by extension and tries
delimited text for other files, including CSV and TSV. A trailing `+N`
before the extension identifies a revision, even in an original filename.

Run `uv run python -m unittest discover -s tests` for the HTTP and storage
tests and `node frontend/test-import.mjs` for browser engine imports.

## How querying works

1. Page load fetches the sample schema via HTMX and the upload list.
2. **Run on server** sends the SQL to `POST /api/sql`; the parquet result is
   registered in duckdb-wasm as table `result` and rendered (max 500 rows).
3. **Run on client** executes SQL against `uploaded` or `result` inside duckdb-wasm and
   replaces the displayed table (the `result` table itself is untouched).

## Synthetic loan fixtures

Choose either file from `fixtures/` in the uploader. Both are committed
Parquet files generated from a fixed seed without real borrower information.

| File | Rows | Grain |
|---|---:|---|
| `loan_origination.parquet` | 1,500 | One US fixed-rate installment loan per `loan_id`, originated January 2022 through November 2025 |
| `loan_performance.parquet` | 29,081 | One row per `loan_id` and `reporting_date`, starting the following month through payoff, charge-off or December 2025 |

Money is in USD. Rates and debt-to-income ratios are percentage points.
The simulation uses 30-day delinquency buckets, applies payments to the
oldest outstanding installments and charges off remaining principal at
120 days. It includes catch-up payments and early payoffs.

The browser loads one file at a time. To join both directly in DuckDB
from the repository root, run

```sql
SELECT o.purpose, p.status, count(*) AS loans, sum(p.ending_balance) AS balance
FROM 'fixtures/loan_origination.parquet' o
JOIN 'fixtures/loan_performance.parquet' p USING (loan_id)
WHERE p.reporting_date = DATE '2025-12-31'
GROUP BY o.purpose, p.status
ORDER BY o.purpose, p.status;
```

Regenerate both files with `uv run python fixtures/generate.py`.
