// Copies the duckdb-wasm binary assets next to the esbuild bundle so the
// browser can load them as plain static files.
const fs = require("fs");
const path = require("path");

const dist = path.join(__dirname, "node_modules", "@duckdb", "duckdb-wasm", "dist");
const out = path.join(__dirname, "static", "duckdb");
fs.mkdirSync(out, { recursive: true });
for (const f of [
  "duckdb-mvp.wasm",
  "duckdb-eh.wasm",
  "duckdb-browser-mvp.worker.js",
  "duckdb-browser-eh.worker.js",
]) {
  fs.copyFileSync(path.join(dist, f), path.join(out, f));
  console.log("copied", f);
}
