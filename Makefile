.PHONY: help setup build run dev recreate-db smoke clean clean-data

help: ## Show available tasks
	@grep -E '^[a-zA-Z_-]+:.*?## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[36m%-14s\033[0m %s\n", $$1, $$2}'

setup: ## Create the uv venv, install deps, download data + create db (if missing)
	uv sync
	uv run python3 setup.py

build: ## Install npm deps and build the frontend bundle
	cd frontend && npm install && npm run build

run: ## Start the backend server on http://127.0.0.1:8000
	uv run python3 -m backend.server

dev: setup build run ## Full local develop start: setup, build, run

recreate-db: ## Force-recreate data/app.db from the sample parquet
	uv run python3 setup.py --create-db

smoke: ## Smoke-test the API of a running server
	curl -sf http://127.0.0.1:8000/api/schema
	curl -sf -X POST --data-binary "SELECT COUNT(*) AS n FROM sample" http://127.0.0.1:8000/api/sql -o /tmp/awsduck-smoke.parquet
	uv run python3 -c "import duckdb; print('smoke rows:', duckdb.connect().execute(\"SELECT n FROM read_parquet('/tmp/awsduck-smoke.parquet')\").fetchone()[0])"

clean: ## Remove frontend build artifacts and node_modules
	rm -rf frontend/node_modules frontend/static

clean-data: ## Remove downloaded parquet and the DuckDB database
	rm -rf data
