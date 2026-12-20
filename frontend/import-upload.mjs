let fileId = 0;

// Generated virtual paths keep user filenames out of SQL.
export async function importUpload(db, conn, name, bytes) {
  const extension = name.split(".").pop().toLowerCase();
  let path = "selected.csv";
  let reader = "read_csv_auto";
  if (extension === "parquet") {
    path = "selected.parquet";
    reader = "read_parquet";
  } else if (["json", "jsonl", "ndjson"].includes(extension)) {
    path = "selected.json";
    reader = "read_json_auto";
  }
  path = ++fileId + "-" + path;
  await db.registerFileBuffer(path, bytes);
  try {
    await conn.query(`CREATE OR REPLACE TABLE uploaded AS SELECT * FROM ${reader}('${path}')`);
    const schema = await conn.query("DESCRIBE uploaded");
    return schema.toArray().map(row => [row.column_name, row.column_type]);
  } finally {
    await db.dropFile(path);
  }
}
