#!/usr/bin/env python3
"""Standalone static HTTP server for RMMZ/almiocion dist-pak (with Range 206 support)."""
import argparse
import mimetypes
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_DIR = os.path.join(ROOT, "dist-pak")

EXTRA_MIME = {
    ".js": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".wasm": "application/wasm",
    ".xip": "application/octet-stream",
    ".avif": "image/avif",
    ".webp": "image/webp",
    ".png": "image/png",
    ".ogg": "audio/ogg",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".ttf": "font/ttf",
}
RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def guess_mime(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    return EXTRA_MIME.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"


def make_handler(serve_dir: str):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def do_HEAD(self):
            self._serve(head_only=True)

        def do_GET(self):
            self._serve(head_only=False)

        def _serve(self, head_only: bool):
            rel = unquote(urlsplit(self.path).path).lstrip("/")
            if not rel:
                rel = "index.html"
            rel_norm = os.path.normpath(rel).lstrip(os.sep)
            if rel_norm.startswith(".."):
                self.send_error(403)
                return
            full = os.path.join(serve_dir, rel_norm)
            if os.path.isdir(full):
                full = os.path.join(full, "index.html")
            if not os.path.isfile(full):
                self.send_error(404)
                return

            size = os.path.getsize(full)
            start, end, status = 0, max(0, size - 1), 200
            rng = self.headers.get("Range")
            if rng:
                m = RANGE_RE.match(rng.strip())
                if m:
                    s_str, e_str = m.groups()
                    if s_str and e_str:
                        start, end = int(s_str), int(e_str)
                    elif s_str:
                        start = int(s_str)
                    elif e_str:
                        start = max(0, size - int(e_str))
                    end = min(end, size - 1)
                    if start > end or start >= size:
                        self.send_response(416)
                        self.send_header("Content-Range", f"bytes */{size}")
                        self.send_header("Content-Length", "0")
                        self.end_headers()
                        return
                    status = 206

            length = 0 if size == 0 else (end - start + 1)
            self.send_response(status)
            self.send_header("Content-Type", guess_mime(full))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            if full.endswith(("sw.js", ".html")):
                self.send_header("Cache-Control", "no-cache")
            else:
                self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()
            if head_only or length == 0:
                return
            try:
                with open(full, "rb") as f:
                    f.seek(start)
                    rem = length
                    while rem > 0:
                        chunk = f.read(min(131072, rem))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        rem -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    return Handler


class ReusableServer(ThreadingHTTPServer):
    allow_reuse_address = True


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=DEFAULT_DIR)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8796)
    args = ap.parse_args()
    srv = ReusableServer((args.host, args.port), make_handler(os.path.abspath(args.dir)))
    print(f"Almiocion RMMZ standalone server: http://{args.host}:{args.port}/", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        srv.shutdown()
