# %CopyrightBegin%
#
# SPDX-License-Identifier: Apache-2.0
#
# Copyright 2026 alexvyber <95688435+alexvyber@users.noreply.github.com>
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#
# %CopyrightEnd%
"""Serve local coverage on IPv4 loopback. No build or test execution routes."""

import argparse
import gzip
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import sqlite3
from urllib.parse import parse_qsl, urlsplit

from explorer import Explorer


def server(root, port, assets, combine=()):
    app = Explorer(root, combine)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            url = urlsplit(self.path)
            status = 200
            if url.path.startswith("/api/"):
                try:
                    data = app.api(url.path[5:], dict(parse_qsl(url.query)))
                except (KeyError, ValueError, OSError, sqlite3.Error):
                    status, data = 404, {"error": "Coverage data unavailable for this selection"}
                payload = json.dumps(data, separators=(",", ":")).encode()
                mime = "application/json"
            else:
                name = url.path[1:] or "index.html"
                path = (assets / name).resolve()
                if path.parent != assets or not path.is_file():
                    self.send_error(404)
                    return
                payload = path.read_bytes()
                mime = mimetypes.guess_type(name)[0] or "application/octet-stream"
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'self' 'unsafe-inline'; "
                             "worker-src 'self' blob:; img-src 'self' data:; "
                             "frame-ancestors 'none'; object-src 'none'")
            if len(payload) > 1024 and "gzip" in self.headers.get("Accept-Encoding", ""):
                payload = gzip.compress(payload, compresslevel=3)
                self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--combine", action="append", default=[], metavar="NAME=A,B[,C]",
                        help="Show a union of compatible campaigns, in addition to each input")
    options = parser.parse_args()
    assets = Path(__file__).resolve().parent / "dist"
    if not (assets / "index.html").is_file():
        parser.error("Build the explorer with npm run build first")
    with server(options.root, options.port, assets, options.combine) as httpd:
        print(f"Coverage explorer on http://127.0.0.1:{httpd.server_port}", flush=True)
        httpd.serve_forever()


if __name__ == "__main__":
    main()
