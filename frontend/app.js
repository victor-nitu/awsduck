import * as duckdb from "@duckdb/duckdb-wasm";
import "htmx.org";
import { importUpload } from "./import-upload.mjs";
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

    await renderFromSQL("SELECT * FROM result");
  } catch (e) {
    showError(String(e));
  }
}

async function runClientQuery() {
  clearError();
  const sql = document.getElementById("sql-client").value;
  try {
    await renderFromSQL(sql);
  } catch (e) {
    showError(String(e));
  }
}

document.addEventListener("DOMContentLoaded", async () => {
  initUploader(() => ({ db, conn }), refreshFiles);
  document.getElementById("refresh-files").onclick = () => refreshFiles();
  loadButton.onclick = loadFile;
  refreshFiles();
  document.getElementById("run-server").addEventListener("click", runServerQuery);
  document.getElementById("run-client").addEventListener("click", runClientQuery);
  try {
    await initDuck();
    updateLoadButton();
    document.getElementById("duck-status").textContent = "client-side duckdb ready";
  } catch (e) {
    showError("failed to start duckdb-wasm: " + e);
  }
});


const picker = document.getElementById("revision");
const loadButton = document.getElementById("load-file");
const fileStatus = document.getElementById("file-status");
let refreshing = 0;
let loading = false;

function updateLoadButton() {
  loadButton.disabled = !conn || !picker.value || loading;
}

async function refreshFiles(preferred = picker.value) {
  const request = ++refreshing;
  try {
    const response = await fetch("/api/uploads", { cache: "no-store" });
    if (!response.ok) throw new Error(await response.text());
    const files = await response.json();
    if (request !== refreshing) return;
    picker.replaceChildren();
    let group;
    for (const { base, revision, name } of files) {
      if (!group || group.label !== base) {
        group = document.createElement("optgroup");
        group.label = base;
        picker.append(group);
      }
      group.append(new Option(name + (revision ? " · Revision " + revision : " · Original"), name));
    }
    if (files.some(file => file.name === preferred)) picker.value = preferred;
    if (!loading) fileStatus.textContent = files.length
      ? "Select a revision to inspect its columns and preview rows."
      : "No files yet. Upload a file above to get started.";
    updateLoadButton();
  } catch (error) {
    if (request === refreshing) fileStatus.textContent = error.message;
  }
}

async function loadFile() {
  const name = picker.value;
  loading = picker.disabled = true;
  updateLoadButton();
  clearError();
  fileStatus.textContent = `Loading ${name}…`;
  try {
    const response = await fetch("/api/uploads/" + encodeURIComponent(name), { cache: "no-store" });
    if (!response.ok) throw new Error(`Download failed (HTTP ${response.status}). Refresh the file list and retry.`);
    const columns = await importUpload(db, conn, name, new Uint8Array(await response.arrayBuffer()));
    document.getElementById("active-file").textContent = `uploaded · ${name}`;
    document.getElementById("file-schema").replaceChildren(...columns.map(([field, type]) => {
      const item = document.createElement("li");
      const label = document.createElement("code");
      label.textContent = field;
      const detail = document.createElement("span");
      detail.className = "type";
      detail.textContent = type;
      item.append(label, detail);
      return item;
    }));
    const sql = "SELECT * FROM uploaded";
    const editor = document.getElementById("sql-client");
    if (editor.value === editor.defaultValue) editor.value = sql;
    fileStatus.textContent = "Loaded. Query uploaded in the client editor below.";
    await renderFromSQL(sql);
  } catch (error) {
    fileStatus.textContent = error.message;
  } finally {
    loading = picker.disabled = false;
    updateLoadButton();
  }
}
