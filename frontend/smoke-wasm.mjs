// Node smoke test replicating app.js's duckdb-wasm flow against the live server.
// Run: node smoke-wasm.mjs   (server must be running on 127.0.0.1:8000)
import { Worker as NodeWorker } from "node:worker_threads";
import { createRequire } from "node:module";
import * as duckdb from "@duckdb/duckdb-wasm";

const require = createRequire(import.meta.url);
import { pathToFileURL } from "node:url";

// Minimal web-style Worker adapter over node:worker_threads (what duckdb-wasm expects).
// Entry point is duckdb-node.cjs itself, which then loads the real worker module
// via workerData.mod — mirroring the shim inside duckdb-node.cjs.
class Worker extends NodeWorker {
  constructor(modPath) {
    super(require.resolve("@duckdb/duckdb-wasm"), {
      workerData: { mod: modPath },
    });
    this._listeners = {};
    this.on("message", (data) => this._emit("message", { data }));
    this.on("error", (err) => this._emit("error", err));
  }
  addEventListener(type, fn) {
    (this._listeners[type] ??= []).push(fn);
  }
  _emit(type, ev) {
    for (const f of this._listeners[type] || []) f(ev);
  }
}

const bundle = {
  mainModule: require.resolve("@duckdb/duckdb-wasm/dist/duckdb-mvp.wasm"),
  mainWorker: require.resolve("@duckdb/duckdb-wasm/dist/duckdb-node-mvp.worker.cjs"),
};

const worker = new Worker(bundle.mainWorker);
const db = new duckdb.AsyncDuckDB(new duckdb.ConsoleLogger(), worker);
await db.instantiate(bundle.mainModule, null);
const conn = await db.connect();
console.log("duckdb-wasm instantiated");

// same as runServerQuery: fetch parquet from the server
const res = await fetch("http://127.0.0.1:8000/api/sql", {
  method: "POST",
  body: "SELECT * FROM sample LIMIT 10",
});
if (!res.ok) throw new Error("server returned " + res.status + ": " + await res.text());
const buf = new Uint8Array(await res.arrayBuffer());
console.log("fetched parquet bytes:", buf.length);

await db.registerFileBuffer("result.parquet", buf);
await conn.query(
  "CREATE OR REPLACE TABLE result AS SELECT * FROM read_parquet('result.parquet')"
);
console.log("result table loaded");

// same as renderFromSQL
const clean = "SELECT * FROM result";
const countRes = await conn.query(`SELECT COUNT(*) AS n FROM (${clean})`);
const total = Number(countRes.toArray()[0].n);
const out = await conn.query(`SELECT * FROM (${clean}) LIMIT 500`);
const rows = out.toArray();
const cols = out.schema.fields.map((f) => f.name);
console.log("total:", total, "cols:", cols, "first row:", rows[0]);

// client-side style query against result
const c2 = await conn.query("SELECT category, COUNT(*) AS n FROM result GROUP BY category");
console.log("client-style query:", c2.toArray());
await conn.close();
await db.terminate();
worker.terminate();
console.log("SMOKE OK");
