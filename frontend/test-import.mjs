import assert from "node:assert/strict";
import { startDuck } from "./wasm-test.mjs";
import { importUpload } from "./import-upload.mjs";

import { readFile } from "node:fs/promises";

const { db, conn } = await startDuck();
async function loadFixture(name) {
  const bytes = await readFile(new URL(`../fixtures/${name}.parquet`, import.meta.url));
  return importUpload(db, conn, name + ".parquet", new Uint8Array(bytes));
}

try {
  const load = (name, text) => importUpload(db, conn, name, new TextEncoder().encode(text));
  const sum = async () => Number((await conn.query("SELECT sum(x) AS total FROM uploaded")).get(0).total);
  await conn.query("CREATE TABLE result AS SELECT 42 AS x");
  const schema = await load("it's+1.csv", "x,y\n1,a\n2,b\n");
  assert.deepEqual(schema, [["x", "BIGINT"], ["y", "VARCHAR"]]);
  assert.equal(await sum(), 3);
  await load("other.tsv", "x\ty\n4\ta\n5\tb\n");
  assert.equal(await sum(), 9);
  await load("next.jsonl", '{"x":7}\n{"x":8}\n');
  assert.equal(await sum(), 15);
  await loadFixture("loan_origination");
  await conn.query("CREATE TABLE loans AS SELECT * FROM uploaded");
  await loadFixture("loan_performance");
  const totals = await conn.query(`
    SELECT count(*) AS reports, count(DISTINCT loan_id) AS loans
    FROM uploaded JOIN loans USING (loan_id)
  `);
  assert.equal(Number(totals.get(0).reports), 29081);
  assert.equal(Number(totals.get(0).loans), 1500);
  await assert.rejects(load("bad.parquet", "invalid"));
  assert.equal(Number((await conn.query("SELECT count(*) AS n FROM uploaded")).get(0).n), 29081);
  assert.equal((await conn.query("SELECT x FROM result")).get(0).x, 42);
} finally {
  await conn.close();
  await db.terminate();
}
