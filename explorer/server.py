# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 Ibrahim Siddig
"""GesetzGraph Explorer: a small web server for browsing the statute graph (start it with serve.sh).

    python bundesrecht-kg/explorer/server.py [--data DIR] [--host 0.0.0.0] [--port 8050]

Serves the page in static/ and a read-only JSON API (graph_api.py does the work):

    GET  /api/laws                          every law (for the law picker)
    GET  /api/dashboard                     the numbers of the whole graph (start page)
    GET  /api/overview?codes=BGB,HGB        laws as nodes, citations between laws (no codes = strongest flows of all)
    GET  /api/children?id=BGB::§ 433        child nodes in the order of the law
    GET  /api/node?id=BGB::§ 433::Abs 1     one node: path, texts, citation spans, citations in and out
    GET  /api/search?q=§ 433 BGB&codes=BGB  a citation or a text -> nodes
    POST /api/edges   {"visible": [ids]}    citations among the drawn nodes, lifted to drawn ancestors

If the environment variable EXPLORER_PASSWORD is set, every request needs HTTP basic auth with that password
(any user name).
"""
from __future__ import annotations

import argparse
import base64
import json
import logging
import mimetypes
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
from graph_api import GraphAPI  # noqa: E402

STATIC = Path(__file__).resolve().parent / "static"
DEFAULT_DATA = Path(__file__).resolve().parents[1] / "data" / "kg"
log = logging.getLogger("explorer")


class Handler(BaseHTTPRequestHandler):
    api: GraphAPI = None            # set in main()
    password: str | None = None

    # ------------------------------------------------------------------ routing
    def do_GET(self) -> None:
        if not self._authorised():
            return
        url = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        codes = [c for c in q.get("codes", "").split(",") if c]
        routes = {
            "/api/laws": lambda: self.api.laws(),
            "/api/dashboard": lambda: self.api.dashboard(),
            "/api/overview": lambda: self.api.overview(codes or None, int(q.get("limit", 300))),
            "/api/children": lambda: self.api.children(q["id"]),
            "/api/node": lambda: self.api.node(q["id"]),
            "/api/search": lambda: self.api.search(q.get("q", ""), codes or None),
        }
        if url.path in routes:
            self._json(routes[url.path])
        else:
            self._static(url.path)

    def do_POST(self) -> None:
        if not self._authorised():
            return
        if urlparse(self.path).path != "/api/edges":
            return self.send_error(404)
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
        self._json(lambda: self.api.visible_edges(body.get("visible", [])))

    # ------------------------------------------------------------------ responses
    def _json(self, compute) -> None:
        start = time.time()
        try:
            payload, status = compute(), 200
        except KeyError as e:
            payload, status = {"error": f"unknown node or parameter: {e}"}, 404
        except Exception as e:                       # never let one request stop the server
            log.exception("request failed: %s", self.path)
            payload, status = {"error": f"{type(e).__name__}: {e}"}, 500
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        log.info("%s %s %d %.2fs", self.command, self.path[:120], status, time.time() - start)

    def _static(self, path: str) -> None:
        """Only files inside static/ are served (no path from the request can leave that folder)."""
        target = (STATIC / (path.lstrip("/") or "index.html")).resolve()
        if STATIC not in target.parents or not target.is_file():
            return self.send_error(404)
        data = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", (mimetypes.guess_type(target.name)[0] or "application/octet-stream")
                         + ("; charset=utf-8" if target.suffix in (".html", ".js", ".css") else ""))
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authorised(self) -> bool:
        if not self.password:
            return True
        header = self.headers.get("Authorization", "")
        if header.startswith("Basic "):
            _, _, given = base64.b64decode(header[6:]).decode("utf-8", "replace").partition(":")
            if given == self.password:
                return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="GesetzGraph Explorer"')
        self.end_headers()
        return False

    def log_message(self, fmt, *args) -> None:       # requests are logged by _json
        pass


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=DEFAULT_DATA,
                        help="folder with codes_graph.pkl (and citation_spans.jsonl); default: data/kg")
    parser.add_argument("--host", default="127.0.0.1", help="0.0.0.0 = reachable from other machines")
    parser.add_argument("--port", type=int, default=8050)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    if not (args.data / "codes_graph.pkl").exists():
        sys.exit(f"no graph in {args.data}: build it first with bundesrecht-kg/src/build_graph.sh --all")
    start = time.time()
    Handler.api = GraphAPI.load(args.data)
    Handler.password = os.environ.get("EXPLORER_PASSWORD") or None
    Handler.api.dashboard()                          # computed once, before the first visitor arrives
    log.info("loaded %s: %d nodes, %d edges, %d citation spans in %.1f s", args.data,
             Handler.api.graph.number_of_nodes(), Handler.api.graph.number_of_edges(),
             sum(len(v) for v in Handler.api.spans.values()), time.time() - start)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    log.info("serving on http://%s:%d%s", args.host, args.port, " (password protected)" if Handler.password else "")
    server.serve_forever()


if __name__ == "__main__":
    main()
