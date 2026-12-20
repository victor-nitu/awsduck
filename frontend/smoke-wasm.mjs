// Node smoke test replicating app.js's duckdb-wasm flow against the live server.
// Run: node smoke-wasm.mjs   (server must be running on 127.0.0.1:8000)
import { startDuck } from "./wasm-test.mjs";
const { db, conn, worker } = await startDuck();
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
const c2 = await conn.query("SELECT Survived, COUNT(*) AS n FROM result GROUP BY Survived");
console.log("client-style query:", c2.toArray());
await conn.close();
await db.terminate();
worker.terminate();
console.log("SMOKE OK");
