import assert from "node:assert/strict";
import { startDuck } from "./wasm-test.mjs";
import { importUpload } from "./import-upload.mjs";

import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

const { db, conn } = await startDuck();
const dir = mkdtempSync(join(tmpdir(), "awsduck-"));
const path = join(dir, "sample.parquet");
try {
  const load = (name, text) => importUpload(db, conn, name, new TextEncoder().encode(text));
  const sum = async () => Number((await conn.query("SELECT sum(x) AS total FROM uploaded")).get(0).total);
  await conn.query("CREATE TABLE result AS SELECT 42 AS x");
  const schema = await load("it's+1.csv", "x,y\n1,a\n2,b\n");
  assert.deepEqual(schema, [["x", "BIGINT"], ["y", "VARCHAR"]]);
  assert.equal(await sum(), 3);
  await conn.query(`COPY uploaded TO '${path.replaceAll("'", "''")}' (FORMAT PARQUET)`);
  await load("other.tsv", "x\ty\n4\ta\n5\tb\n");
  assert.equal(await sum(), 9);
  await load("next.jsonl", '{"x":7}\n{"x":8}\n');
  assert.equal(await sum(), 15);
  await importUpload(db, conn, "sample.parquet", await db.copyFileToBuffer(path));
  assert.equal(await sum(), 3);
  await assert.rejects(load("bad.parquet", "invalid"));
  assert.equal(await sum(), 3);
  assert.equal((await conn.query("SELECT x FROM result")).get(0).x, 42);
} finally {
  rmSync(dir, { recursive: true });
  await conn.close();
  await db.terminate();
}
