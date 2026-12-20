import http.client
import json
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from backend.server import Handler
from backend.uploads import S3Storage, next_name, revision_name


class UploadTests(unittest.TestCase):
    def test_revision_names(self):
        self.assertEqual(revision_name("report.csv", 1), "report+1.csv")
        self.assertEqual(next_name("report.csv", {"report.csv", "report+1.csv"}.__contains__), "report+2.csv")
        with self.assertRaises(ValueError):
            next_name("../secret", lambda _: False)

    def test_local_http_upload_and_revision(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"AWSDUCK_STORAGE": "local", "AWSDUCK_UPLOAD_DIR": directory}):
            server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                def request(method, path, body=b"", headers=None):
                    connection = http.client.HTTPConnection("127.0.0.1", server.server_port)
                    connection.request(method, path, body=body, headers=headers or {})
                    response = connection.getresponse()
                    result = response.status, response.read()
                    connection.close()
                    return result

                def prepare():
                    status, payload = request("POST", "/api/uploads/prepare", json.dumps({"name": "data.csv"}).encode())
                    self.assertEqual(status, 200)
                    return json.loads(payload)

                self.assertEqual(request("GET", "/api/uploads"), (200, b"[]"))
                first = prepare()
                self.assertEqual(first["name"], "data.csv")
                self.assertEqual(request("PUT", first["url"], b"a,b\n1,2\n")[0], 201)
                self.assertEqual(request("PUT", first["url"], b"replacement")[0], 409)
                second = prepare()
                self.assertEqual(second["name"], "data+1.csv")
                self.assertEqual(request("PUT", second["url"], b"a,b\n3,4\n")[0], 201)
                (Path(directory) / "link").symlink_to(Path(directory) / "data.csv")
                self.assertEqual(request("GET", "/api/uploads/link")[0], 404)
                self.assertEqual(request("GET", "/api/uploads/..%2Fsecret")[0], 400)
                self.assertEqual(json.loads(request("GET", "/api/uploads")[1]), [
                    {"name": "data+1.csv", "base": "data.csv", "revision": 1},
                    {"name": "data.csv", "base": "data.csv", "revision": 0},
                ])
                self.assertEqual(request("GET", second["url"]), (200, b"a,b\n3,4\n"))
                self.assertEqual((Path(directory) / "data.csv").read_bytes(), b"a,b\n1,2\n")
                self.assertEqual((Path(directory) / "data+1.csv").read_bytes(), b"a,b\n3,4\n")
                self.assertEqual(request("POST", "/api/uploads/prepare", b'{"name":"../secret"}')[0], 400)
            finally:
                server.shutdown()
                server.server_close()
                worker.join()

    def test_s3_presign_has_two_hour_expiry_and_conditional_write(self):
        env = {"AWSDUCK_S3_ENDPOINT": "https://objects.example.test",
               "AWSDUCK_S3_BUCKET": "bucket", "AWSDUCK_S3_REGION": "us-east-1",
               "AWS_ACCESS_KEY_ID": "test-access", "AWS_SECRET_ACCESS_KEY": "test-secret"}
        with patch.dict(os.environ, env, clear=True):
            storage = S3Storage()
            read = urlsplit(storage.presign("a +1.csv", "GET", 600)["url"])
            self.assertEqual(read.path, "/bucket/uploads/a%20%2B1.csv")
            self.assertEqual(parse_qs(read.query)["X-Amz-SignedHeaders"], ["host"])
            with patch.object(storage, "_list_keys", return_value={"uploads/data.csv"}):
                result = storage.prepare("data.csv")
        url = urlsplit(result["url"])
        params = parse_qs(url.query)
        self.assertEqual(result["name"], "data+1.csv")
        self.assertEqual(url.path, "/bucket/uploads/data%2B1.csv")
        self.assertEqual(params["X-Amz-Expires"], ["7200"])
        self.assertEqual(params["X-Amz-SignedHeaders"], ["host;if-none-match"])
        self.assertEqual(result["headers"], {"If-None-Match": "*"})
        self.assertEqual(len(params["X-Amz-Signature"][0]), 64)

    def test_s3_listing_reads_existing_keys(self):
        env = {"AWSDUCK_S3_ENDPOINT": "https://objects.example.test",
               "AWSDUCK_S3_BUCKET": "bucket", "AWS_ACCESS_KEY_ID": "test-access",
               "AWS_SECRET_ACCESS_KEY": "test-secret"}
        xml = b"<ListBucketResult><Contents><Key>uploads/data.csv</Key></Contents><IsTruncated>false</IsTruncated></ListBucketResult>"

        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def read(self):
                return xml

        with patch.dict(os.environ, env, clear=True), patch("backend.uploads.urllib.request.urlopen", return_value=Response()) as urlopen:
            keys = S3Storage()._list_keys()
        self.assertEqual(keys, {"uploads/data.csv"})
        request = urlopen.call_args.args[0]
        self.assertIn("list-type=2", request.full_url)
        self.assertIn("prefix=uploads%2F", request.full_url)
        self.assertIn("Authorization", request.headers)


if __name__ == "__main__":
    unittest.main()
