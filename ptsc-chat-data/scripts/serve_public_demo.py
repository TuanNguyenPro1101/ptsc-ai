#!/usr/bin/env python3
from __future__ import annotations

import argparse
import http.client
import mimetypes
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit


class PublicDemoHandler(BaseHTTPRequestHandler):
    server_version = "ORCAPublicDemo/1.0"

    def do_HEAD(self) -> None:
        self._handle(send_body=False)

    def do_GET(self) -> None:
        self._handle()

    def do_POST(self) -> None:
        self._handle()

    def do_PUT(self) -> None:
        self._handle()

    def do_PATCH(self) -> None:
        self._handle()

    def do_DELETE(self) -> None:
        self._handle()

    def do_OPTIONS(self) -> None:
        self._proxy()

    def _handle(self, send_body: bool = True) -> None:
        if self.path.startswith("/api/"):
            self._proxy(send_body=send_body)
            return
        self._serve_static(send_body=send_body)

    def _proxy(self, send_body: bool = True) -> None:
        backend_host = self.server.backend_host  # type: ignore[attr-defined]
        backend_port = self.server.backend_port  # type: ignore[attr-defined]
        length = int(self.headers.get("Content-Length", "0") or 0)
        body = self.rfile.read(length) if length else None

        conn = http.client.HTTPConnection(backend_host, backend_port, timeout=60)
        try:
            forward_headers = {
                key: value
                for key, value in self.headers.items()
                if key.lower() not in {"host", "connection", "content-length"}
            }
            forward_headers["Host"] = f"{backend_host}:{backend_port}"
            conn.request(self.command, self.path, body=body, headers=forward_headers)
            resp = conn.getresponse()
            payload = resp.read()
            self.send_response(resp.status, resp.reason)
            for key, value in resp.getheaders():
                lower = key.lower()
                if lower in {"transfer-encoding", "connection", "content-length"}:
                    continue
                self.send_header(key, value)
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            if send_body and payload:
                self.wfile.write(payload)
        finally:
            conn.close()

    def _serve_static(self, send_body: bool = True) -> None:
        dist_dir = self.server.dist_dir  # type: ignore[attr-defined]
        parsed = urlsplit(self.path)
        rel_path = parsed.path.lstrip("/") or "index.html"
        candidate = (dist_dir / rel_path).resolve()
        try:
            candidate.relative_to(dist_dir)
        except ValueError:
            self.send_error(403)
            return

        if candidate.is_dir():
            candidate = candidate / "index.html"

        if not candidate.exists() or not candidate.is_file():
            candidate = dist_dir / "index.html"
            if not candidate.exists():
                self.send_error(404)
                return

        content = candidate.read_bytes()
        mime_type, _ = mimetypes.guess_type(str(candidate))
        self.send_response(200)
        self.send_header("Content-Type", mime_type or "application/octet-stream")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        if send_body:
            self.wfile.write(content)


def main() -> int:
    parser = argparse.ArgumentParser(description="Serve the built ORCA frontend and proxy /api to the backend.")
    parser.add_argument("--dist-dir", default=str(Path(__file__).resolve().parents[1] / "frontend" / "dist"))
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5173)
    parser.add_argument("--backend-host", default="127.0.0.1")
    parser.add_argument("--backend-port", type=int, default=8010)
    args = parser.parse_args()

    dist_dir = Path(args.dist_dir).resolve()
    if not (dist_dir / "index.html").exists():
        raise SystemExit(f"Missing frontend build at {dist_dir}. Run npm run build in frontend first.")

    server = ThreadingHTTPServer((args.host, args.port), PublicDemoHandler)
    server.dist_dir = dist_dir  # type: ignore[attr-defined]
    server.backend_host = args.backend_host  # type: ignore[attr-defined]
    server.backend_port = args.backend_port  # type: ignore[attr-defined]
    print(f"Serving public demo on http://{args.host}:{args.port} from {dist_dir}")
    server.serve_forever()


if __name__ == "__main__":
    raise SystemExit(main())
