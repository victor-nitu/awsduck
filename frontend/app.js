import * as duckdb from "@duckdb/duckdb-wasm";
import "htmx.org";
import { initUploader } from "./uploader.js";

const ROW_CAP = 500;

const BUNDLES = {
  mvp: {
    mainModule: "/static/duckdb/duckdb-mvp.wasm",
    mainWorker: "/static/duckdb/duckdb-browser-mvp.worker.js",
  },
  eh: {
    mainModule: "/static/duckdb/duckdb-eh.wasm",
    mainWorker: "/static/duckdb/duckdb-browser-eh.worker.js",
  },
};

let db = null;
let conn = null;
let hasResult = false;

async function initDuck() {
  const bundle = await duckdb.selectBundle(BUNDLES);
  const worker = new Worker(bundle.mainWorker);
  db = new duckdb.AsyncDuckDB(new duckdb.ConsoleLogger(), worker);
  await db.instantiate(bundle.mainModule, bundle.pthreadWorker);
  conn = await db.connect();
}

function stripSemicolons(sql) {
  return sql.replace(/;+\s*$/, "").trim();
}

function showError(msg) {
  const el = document.getElementById("error");
  el.textContent = msg;
  el.hidden = false;
}

function clearError() {
  const el = document.getElementById("error");
  el.textContent = "";
  el.hidden = true;
}

function escapeHtml(s) {
  return String(s)
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

async function renderFromSQL(sql) {
  const clean = stripSemicolons(sql);
  const countRes = await conn.query(`SELECT COUNT(*) AS n FROM (${clean})`);
  const total = Number(countRes.toArray()[0].n);
  const res = await conn.query(`SELECT * FROM (${clean}) LIMIT ${ROW_CAP}`);
  const rows = res.toArray();
  const cols = res.schema.fields.map((f) => f.name);

  let html = "<table><thead><tr>";
  for (const c of cols) html += `<th>${escapeHtml(c)}</th>`;
  html += "</tr></thead><tbody>";
  for (const row of rows) {
    html += "<tr>";
    for (const c of cols) {
      const v = row[c];
      html += `<td>${v === null ? "<i>null</i>" : escapeHtml(v)}</td>`;
    }
    html += "</tr>";
  }
  html += "</tbody></table>";

  document.getElementById("results").innerHTML = html;
  const note = document.getElementById("results-note");
  note.textContent =
    total > ROW_CAP ? `showing first ${ROW_CAP} of ${total} rows` : `${total} rows`;
}

async function runServerQuery() {
  clearError();
  try {
    const sql = document.getElementById("sql-server").value;
    const res = await fetch("/api/sql", { method: "POST", body: sql });
    if (!res.ok) {
      showError(await res.text());
      return;
    }
    const buf = await res.arrayBuffer();
    // file registration lives on the AsyncDuckDB bindings, not the connection
    await db.registerFileBuffer("result.parquet", new Uint8Array(buf));
    await conn.query(
      "CREATE OR REPLACE TABLE result AS SELECT * FROM read_parquet('result.parquet')"
    );
    hasResult = true;
    await renderFromSQL("SELECT * FROM result");
  } catch (e) {
    showError(String(e));
  }
}

async function runClientQuery() {
  clearError();
  if (!hasResult) {
    showError("run a server query first to load data into the client-side duckdb");
    return;
  }
  const sql = document.getElementById("sql-client").value;
  try {
    await renderFromSQL(sql);
  } catch (e) {
    showError(String(e));
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  initUploader(() => ({ db, conn }));
  document.getElementById("run-server").addEventListener("click", runServerQuery);
  document.getElementById("run-client").addEventListener("click", runClientQuery);
  try {
    await initDuck();
    document.getElementById("duck-status").textContent = "client-side duckdb ready";
  } catch (e) {
    showError("failed to start duckdb-wasm: " + e);
  }
});
