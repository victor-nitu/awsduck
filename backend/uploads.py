"""Upload storage adapters. Configuration and S3 credentials come from the environment."""

import datetime as dt
import hashlib
import hmac
import os
import re
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

from .storage import ROOT

EXPIRY_SECONDS = 7200
NAME_PATTERN = re.compile(r"^[^/\\\x00-\x1f\x7f]+$")


def valid_name(name: str) -> str:
    if not isinstance(name, str) or not name or name in (".", "..") or not NAME_PATTERN.fullmatch(name):
        raise ValueError("invalid file name")
    if len(name.encode("utf-8")) > 255:
        raise ValueError("file name is too long")
    return name


def revision_name(name: str, revision: int) -> str:
    stem, suffix = os.path.splitext(name)
    return name if revision == 0 else f"{stem}+{revision}{suffix}"


def next_name(name: str, exists) -> str:
    valid_name(name)
    for revision in range(10000):
        candidate = revision_name(name, revision)
        if not exists(candidate):
            return candidate
    raise ValueError("too many revisions for this file")


def local_dir() -> Path:
    return Path(os.environ.get("AWSDUCK_UPLOAD_DIR", str(ROOT / "uploads"))).expanduser().resolve()


def storage_mode() -> str:
    mode = os.environ.get("AWSDUCK_STORAGE", "local").lower()
    if mode not in ("local", "s3"):
        raise ValueError("AWSDUCK_STORAGE must be local or s3")
    return mode


def _sign(key: bytes, value: str) -> bytes:
    return hmac.new(key, value.encode(), hashlib.sha256).digest()


class S3Storage:
    def __init__(self):
        required = ("AWSDUCK_S3_ENDPOINT", "AWSDUCK_S3_BUCKET", "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY")
        missing = [key for key in required if not os.environ.get(key)]
        if missing:
            raise ValueError("missing S3 configuration: " + ", ".join(missing))
        endpoint = urllib.parse.urlsplit(os.environ["AWSDUCK_S3_ENDPOINT"])
        if endpoint.scheme not in ("http", "https") or not endpoint.netloc or endpoint.path not in ("", "/"):
            raise ValueError("AWSDUCK_S3_ENDPOINT must be an HTTP(S) origin without a path")
        self.origin = f"{endpoint.scheme}://{endpoint.netloc}"
        self.host = endpoint.netloc
        self.bucket = os.environ["AWSDUCK_S3_BUCKET"]
        self.region = os.environ.get("AWSDUCK_S3_REGION", "us-east-1")
        self.prefix = os.environ.get("AWSDUCK_S3_PREFIX", "uploads/").strip("/")
        self.access = os.environ["AWS_ACCESS_KEY_ID"]
        self.secret = os.environ["AWS_SECRET_ACCESS_KEY"]
        self.token = os.environ.get("AWS_SESSION_TOKEN")

    def key(self, name: str) -> str:
        return f"{self.prefix}/{name}" if self.prefix else name

    def _path(self, key: str = "") -> str:
        return urllib.parse.quote(f"/{self.bucket}/{key}", safe="/-_.~")

    def _signature(self, date: str, string_to_sign: str) -> str:
        key = _sign(("AWS4" + self.secret).encode(), date)
        for value in (self.region, "s3", "aws4_request"):
            key = _sign(key, value)
        return hmac.new(key, string_to_sign.encode(), hashlib.sha256).hexdigest()

    def _scope(self, date: str) -> str:
        return f"{date}/{self.region}/s3/aws4_request"

    def _canonical_query(self, pairs) -> str:
        return "&".join(f"{urllib.parse.quote(str(k), safe='-_.~')}={urllib.parse.quote(str(v), safe='-_.~')}" for k, v in sorted(pairs))

    def _request_signature(self, method, path, pairs, headers, payload_hash, timestamp):
        signed = ";".join(sorted(headers))
        canonical_headers = "".join(f"{k}:{headers[k]}\n" for k in sorted(headers))
        canonical = "\n".join((method, path, self._canonical_query(pairs), canonical_headers, signed, payload_hash))
        digest = hashlib.sha256(canonical.encode()).hexdigest()
        scope = self._scope(timestamp[:8])
        string_to_sign = f"AWS4-HMAC-SHA256\n{timestamp}\n{scope}\n{digest}"
        return signed, self._signature(timestamp[:8], string_to_sign)

    def _list_keys(self) -> set[str]:
        keys = set()
        continuation = None
        while True:
            timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            pairs = [("list-type", "2"), ("prefix", self.key(""))]
            if continuation:
                pairs.append(("continuation-token", continuation))
            path = self._path()
            payload_hash = hashlib.sha256(b"").hexdigest()
            headers = {"host": self.host, "x-amz-content-sha256": payload_hash, "x-amz-date": timestamp}
            if self.token:
                headers["x-amz-security-token"] = self.token
            signed, signature = self._request_signature("GET", path, pairs, headers, payload_hash, timestamp)
            authorization = (f"AWS4-HMAC-SHA256 Credential={self.access}/{self._scope(timestamp[:8])}, "
                             f"SignedHeaders={signed}, Signature={signature}")
            request = urllib.request.Request(self.origin + path + "?" + self._canonical_query(pairs),
                                             headers={**headers, "Authorization": authorization})
            with urllib.request.urlopen(request, timeout=15) as response:
                root = ET.fromstring(response.read())
            for entry in root.findall("{*}Contents"):
                key = entry.findtext("{*}Key")
                if key:
                    keys.add(key)
            if root.findtext("{*}IsTruncated") != "true":
                break
            continuation = root.findtext("{*}NextContinuationToken")
            if not continuation:
                raise ValueError("S3 listing was truncated without a continuation token")
        return keys

    def prepare(self, name: str) -> dict:
        keys = self._list_keys()
        selected = next_name(name, lambda candidate: self.key(candidate) in keys)
        return self.presign(selected, "PUT", EXPIRY_SECONDS)

    def presign(self, selected: str, method: str, expiry: int) -> dict:
        headers = {"If-None-Match": "*"} if method == "PUT" else {}
        signed = {"host": self.host, **{k.lower(): v for k, v in headers.items()}}
        timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        path = self._path(self.key(valid_name(selected)))
        scope = self._scope(timestamp[:8])
        pairs = [("X-Amz-Algorithm", "AWS4-HMAC-SHA256"),
                 ("X-Amz-Credential", f"{self.access}/{scope}"),
                 ("X-Amz-Date", timestamp), ("X-Amz-Expires", str(expiry)),
                 ("X-Amz-SignedHeaders", ";".join(sorted(signed)))]
        if self.token:
            pairs.append(("X-Amz-Security-Token", self.token))
        _, signature = self._request_signature(method, path, pairs, signed,
                                               "UNSIGNED-PAYLOAD", timestamp)
        pairs.append(("X-Amz-Signature", signature))
        return {"name": selected, "url": self.origin + path + "?" + self._canonical_query(pairs),
                "headers": headers, "expires_in": expiry}


def prepare_upload(name: str) -> dict:
    valid_name(name)
    if storage_mode() == "s3":
        return S3Storage().prepare(name)
    directory = local_dir()
    directory.mkdir(parents=True, exist_ok=True)
    selected = next_name(name, lambda candidate: (directory / candidate).exists())
    return {"name": selected, "url": "/api/uploads/" + urllib.parse.quote(selected, safe=""),
            "headers": {}, "expires_in": None}


def save_local(name: str, stream, length: int) -> None:
    if storage_mode() != "local":
        raise ValueError("local upload endpoint is disabled in S3 mode")
    valid_name(name)
    directory = local_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / name
    created = False
    try:
        with path.open("xb") as output:
            created = True
            remaining = length
            while remaining:
                chunk = stream.read(min(1024 * 1024, remaining))
                if not chunk:
                    raise ValueError("incomplete upload")
                output.write(chunk)
                remaining -= len(chunk)
    except Exception:
        if created and path.exists():
            path.unlink()
        raise


def list_uploads() -> list[dict]:
    if storage_mode() == "s3":
        storage = S3Storage()
        prefix = storage.key("")
        names = [key[len(prefix):] for key in storage._list_keys() if key.startswith(prefix)]
    else:
        directory = local_dir()
        if not directory.exists():
            return []
        names = [p.name for p in directory.iterdir() if not p.is_symlink() and p.is_file()]

    files = []
    for name in names:
        try:
            valid_name(name)
        except ValueError:
            continue
        stem, suffix = os.path.splitext(name)
        match = re.fullmatch(r"(.+)\+([1-9][0-9]*)", stem)
        base = match[1] + suffix if match else name
        revision = int(match[2]) if match else 0
        files.append({"name": name, "base": base, "revision": revision})
    return sorted(files, key=lambda f: (f["base"], -f["revision"]))
