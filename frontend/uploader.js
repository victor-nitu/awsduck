let previewId = 0;
const PREVIEW_LINES = 5;
const PREVIEW_BYTES = 256 * 1024;

async function preview(file, getDuck) {
  if (!file.size) throw new Error("The selected file is empty.");
  if (file.name.toLowerCase().endsWith(".parquet")) {
    const { db, conn } = getDuck();
    if (!db || !conn) throw new Error("DuckDB is still starting. Try again in a moment.");
    const path = `__upload_preview_${++previewId}.parquet`;
    await db.registerFileBuffer(path, new Uint8Array(await file.arrayBuffer()));
    let result;
    try {
      result = await conn.query(`SELECT * FROM read_parquet('${path}') LIMIT 5`);
    } finally {
      await db.dropFile(path);
    }
    const columns = result.schema.fields.map((field) => field.name);
    const lines = [columns.join("\t")];
    for (const row of result.toArray()) {
      lines.push(columns.map((column) => String(row[column] ?? "")).join("\t"));
    }
    return { text: lines.join("\n"), note: "First five Parquet rows, read by DuckDB WASM." };
  }
  const bytes = await file.slice(0, PREVIEW_BYTES).arrayBuffer();
  const decoder = new TextDecoder("utf-8", { fatal: true });
  const content = decoder.decode(bytes, { stream: file.size > PREVIEW_BYTES });
  if (content.includes("\0")) throw new Error("This file does not look like readable UTF-8 text or Parquet.");
  const lines = content.split(/\r?\n/).slice(0, PREVIEW_LINES);
  if (lines.every((line) => !line.trim())) throw new Error("No readable lines were found in this file.");
  return { text: lines.join("\n"), note: `First ${lines.length} text lines (UTF-8).` };
}

async function prepare(name) {
  const response = await fetch("/api/uploads/prepare", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}

function sendFile(file, target, progress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("PUT", target.url);
    for (const [name, value] of Object.entries(target.headers)) xhr.setRequestHeader(name, value);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable) progress(Math.round((event.loaded / event.total) * 100));
    };
    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) resolve();
      else if (xhr.status === 409 || xhr.status === 412) reject(Object.assign(new Error("revision collision"), { collision: true }));
      else reject(new Error(`Upload failed (${xhr.status}): ${xhr.responseText || "check storage and CORS settings"}`));
    };
    xhr.onerror = () => reject(new Error("Upload network error. Check storage and CORS settings."));
    xhr.send(file);
  });
}

export function initUploader(getDuck, onUploaded) {
  const fileInput = document.getElementById("upload-file");
  const dialog = document.getElementById("upload-dialog");
  const status = document.getElementById("upload-status");
  const progress = document.getElementById("upload-progress");
  const confirm = document.getElementById("confirm-upload");
  const cancel = document.getElementById("cancel-upload");
  let selected = null;

  document.getElementById("preview-upload").addEventListener("click", async () => {
    selected = fileInput.files[0];
    if (!selected) {
      status.textContent = "Choose a file first.";
      return;
    }
    status.textContent = "Reading preview…";
    try {
      const result = await preview(selected, getDuck);
      document.getElementById("preview-file-name").textContent = `${selected.name} (${selected.size.toLocaleString()} bytes)`;
      document.getElementById("upload-preview").textContent = result.text;
      document.getElementById("preview-note").textContent = result.note;
      status.textContent = "Ready to upload after confirmation.";
      dialog.showModal();
    } catch (error) {
      status.textContent = `Preview failed: ${error.message}`;
    }
  });

  cancel.addEventListener("click", () => dialog.close());
  confirm.addEventListener("click", async () => {
    if (!selected) return;
    confirm.disabled = true;
    cancel.disabled = true;
    progress.hidden = false;
    progress.value = 0;
    try {
      for (let attempt = 0; attempt < 4; attempt++) {
        status.textContent = "Preparing upload…";
        const target = await prepare(selected.name);
        status.textContent = `Uploading ${target.name}…`;
        progress.value = 0;
        try {
          await sendFile(selected, target, (percent) => { progress.value = percent; });
          progress.value = 100;
          status.textContent = `Uploaded ${target.name}`;
          dialog.close();
          onUploaded(target.name);
          fileInput.value = "";
          selected = null;
          return;
        } catch (error) {
          if (!error.collision || attempt === 3) throw error;
        }
      }
    } catch (error) {
      status.textContent = `Upload failed: ${error.message}`;
    } finally {
      confirm.disabled = false;
      cancel.disabled = false;
      progress.hidden = true;
    }
  });
}
