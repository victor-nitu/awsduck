"""Local HTTP adapter (stdlib only). Run with: python3 -m backend.server

Routes:
    GET  /            -> frontend/index.html
    GET  /style.css   -> frontend/style.css
    GET  /static/*    -> frontend/static/*          (esbuild output, duckdb-wasm assets)
    GET  /api/schema  -> JSON column list of `sample`; HTML fragment when the
                         HX-Request header is present (HTMX content negotiation)
    POST /api/sql     -> body is raw SQL; response is the result as parquet bytes
                         (application/octet-stream); 400 + error text on bad SQL
"""

import os
import shutil
import html
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from . import query, schema, uploads

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
HOST, PORT = "127.0.0.1", 8000

CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".wasm": "application/wasm",
    ".parquet": "application/octet-stream",
    ".json": "application/json",
}


def schema_fragment() -> str:
    """HTML fragment listing columns, for HTMX swaps."""
    items = "".join(
        f"<li><code>{html.escape(c['name'])}</code> "
        f"<span class='type'>{html.escape(c['type'])}</span></li>"
        for c in schema.get_schema()
    )
    return f"<ul class='schema-list'>{items}</ul>"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):  # quieter logs
        print(f"{self.address_string()} - {fmt % args}")

    # -- helpers ---------------------------------------------------------
    def _send(self, code: int, body: bytes, content_type: str):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path):
        if not path.is_file() or ".." in path.parts:
            self._send(404, b"not found", "text/plain")
            return
        ctype = CONTENT_TYPES.get(path.suffix, "application/octet-stream")
        self._send(200, path.read_bytes(), ctype)

    # -- routes ----------------------------------------------------------
    def send_upload(self, name):
        uploads.valid_name(name)
        if uploads.storage_mode() == "s3":
            target = uploads.S3Storage().presign(name, "GET", 600)
            self.send_response(302)
            self.send_header("Location", target["url"])
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            return
        path = uploads.local_dir() / name
        if path.is_symlink() or not path.is_file():
            raise FileNotFoundError
        with open(path, "rb", opener=lambda p, flags: os.open(p, flags | os.O_NOFOLLOW)) as source:
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", "attachment")
            self.send_header("Content-Length", str(os.fstat(source.fileno()).st_size))
            self.end_headers()
            shutil.copyfileobj(source, self.wfile)

    def do_GET(self):
        if self.path == "/":
            self._send_file(FRONTEND / "index.html")
        elif self.path == "/style.css":
            self._send_file(FRONTEND / "style.css")
        elif self.path.startswith("/static/"):
            self._send_file(FRONTEND / self.path.lstrip("/"))
        elif self.path == "/api/uploads" or self.path.startswith("/api/uploads/"):
            try:
                if self.path == "/api/uploads":
                    self._send(200, json.dumps(uploads.list_uploads()).encode(), "application/json")
                else:
                    self.send_upload(unquote(self.path[len("/api/uploads/"):], errors="strict"))
            except FileNotFoundError:
                self._send(404, b"File not found", "text/plain")
            except ValueError:
                self._send(400, b"Invalid filename or storage configuration", "text/plain")
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception:
                self._send(502, b"Could not access upload storage", "text/plain")
        elif self.path == "/api/schema":
            try:
                if self.headers.get("HX-Request"):
                    self._send(200, schema_fragment().encode(), "text/html; charset=utf-8")
                else:
                    self._send(200, schema.to_json().encode(), "application/json")
            except Exception as e:
                self._send(500, str(e).encode(), "text/plain")
        else:
            self._send(404, b"not found", "text/plain")

    def do_POST(self):
        if self.path == "/api/uploads/prepare":
            try:
                length = int(self.headers.get("Content-Length", 0))
                if length < 1 or length > 4096:
                    raise ValueError("invalid request size")
                body = json.loads(self.rfile.read(length))
                result = uploads.prepare_upload(body["name"])
                self._send(200, json.dumps(result).encode(), "application/json")
            except (ValueError, KeyError, TypeError, json.JSONDecodeError) as e:
                self._send(400, str(e).encode(), "text/plain; charset=utf-8")
            except Exception as e:
                self._send(502, str(e).encode(), "text/plain; charset=utf-8")
        elif self.path == "/api/sql":
            length = int(self.headers.get("Content-Length", 0))
            sql = self.rfile.read(length).decode("utf-8")
            try:
                parquet = query.run_query(sql)
            except Exception as e:
                self._send(400, str(e).encode(), "text/plain; charset=utf-8")
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header(
                "Content-Disposition", 'attachment; filename="result.parquet"'
            )
            self.send_header("Content-Length", str(len(parquet)))
            self.end_headers()
            self.wfile.write(parquet)
        else:
            self._send(404, b"not found", "text/plain")

    def do_PUT(self):
        path = urlsplit(self.path).path
        if not path.startswith("/api/uploads/"):
            self._send(404, b"not found", "text/plain")
            return
        try:
            length = int(self.headers.get("Content-Length", "-1"))
            if length < 0:
                raise ValueError("Content-Length is required")
            name = unquote(path[len("/api/uploads/"):])
            uploads.save_local(name, self.rfile, length)
            self._send(201, b"uploaded", "text/plain; charset=utf-8")
        except FileExistsError:
            self._send(409, b"revision already exists", "text/plain; charset=utf-8")
        except ValueError as e:
            self._send(400, str(e).encode(), "text/plain; charset=utf-8")
        except OSError as e:
            self._send(500, str(e).encode(), "text/plain; charset=utf-8")


def main():
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"awsduck listening on http://{HOST}:{PORT}")
    server.serve_forever()


if __name__ == "__main__":
    main()
