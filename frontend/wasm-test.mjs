import { Worker as NodeWorker } from "node:worker_threads";
import { createRequire } from "node:module";
import * as duckdb from "@duckdb/duckdb-wasm";

const require = createRequire(import.meta.url);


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

export async function startDuck() {
  const worker = new Worker(bundle.mainWorker);
  const db = new duckdb.AsyncDuckDB(new duckdb.ConsoleLogger(), worker);
  await db.instantiate(bundle.mainModule, null);
  const conn = await db.connect();
  return { db, conn, worker };
}
