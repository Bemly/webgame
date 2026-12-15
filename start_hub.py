#!/usr/bin/env python3
"""
New Nintendo 2DS LL Minecraft Edition — Unified WebGame Hub Server
Serves:
  - http://127.0.0.1:8000/                  -> vue/dist/ (2DS LL Hub UI)
  - http://127.0.0.1:8000/games/eaglercraft -> eaglercraft/dist-pak/
  - http://127.0.0.1:8000/games/queens-casino -> queens-casino/dist-pak/
  - http://127.0.0.1:8000/games/softpal     -> softpal/dist-pak/
  - http://127.0.0.1:8790/                  -> RGSS/blacksouls/dist-pak/ (bs1 & bs2 need root /sw.js scope)

Full HTTP Range (206 Partial Content), precompressed .br support, and MIME types for .xip/.wasm/.js.
"""

import argparse
import mimetypes
import os
import re
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

ROOT = os.path.dirname(os.path.abspath(__file__))

EXTRA_MIME = {
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".wasm": "application/wasm",
    ".xip": "application/octet-stream",
    ".epk": "application/octet-stream",
    ".spk": "application/octet-stream",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".wav": "audio/wav",
    ".mp3": "audio/mpeg",
    ".ogg": "audio/ogg",
    ".woff2": "font/woff2",
}

RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def guess_mime(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    if ext in EXTRA_MIME:
        return EXTRA_MIME[ext]
    mt, _ = mimetypes.guess_type(path)
    return mt or "application/octet-stream"


def make_handler(route_table):
    """
    route_table: list of (url_prefix, fs_root) sorted longest prefix first.
    """

    class HubHandler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            # Compact access log
            sys.stderr.write(f"[{self.server.server_port}] {self.address_string()} - {fmt % args}\n")

        def do_OPTIONS(self):
            self.send_response(204)
            self.send_header("Access-Control-Allow-Origin", "*")
            self.send_header("Access-Control-Allow-Methods", "GET, HEAD, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Range, Content-Type")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_HEAD(self):
            self._handle_get(head_only=True)

        def do_GET(self):
            self._handle_get(head_only=False)

        def _resolve(self, url_path: str):
            for prefix, fs_root in route_table:
                if prefix == "/":
                    rel = url_path.lstrip("/")
                    return prefix, fs_root, rel
                if url_path == prefix:
                    return prefix, fs_root, None  # redirect to trailing slash
                if url_path.startswith(prefix + "/"):
                    rel = url_path[len(prefix) + 1 :]
                    return prefix, fs_root, rel
            return None, None, None

        def _handle_get(self, head_only: bool):
            parsed = urlsplit(self.path)
            url_path = unquote(parsed.path)

            prefix, fs_root, rel = self._resolve(url_path)
            if fs_root is None:
                self._send_text(404, "Not Found")
                return

            if rel is None:
                # Redirect /games/foo -> /games/foo/ so relative ./sw.js works properly!
                loc = prefix + "/" + (f"?{parsed.query}" if parsed.query else "")
                self.send_response(302)
                self.send_header("Location", loc)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            # Prevent path traversal
            rel_norm = os.path.normpath(rel).lstrip(os.sep)
            if rel_norm == ".":
                rel_norm = ""
            if rel_norm.startswith(".."):
                self._send_text(403, "Forbidden")
                return

            full_path = os.path.join(fs_root, rel_norm)
            if os.path.isdir(full_path):
                if not url_path.endswith("/"):
                    loc = url_path + "/" + (f"?{parsed.query}" if parsed.query else "")
                    self.send_response(302)
                    self.send_header("Location", loc)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                full_path = os.path.join(full_path, "index.html")

            if not os.path.isfile(full_path):
                self._send_text(404, f"Not Found: {url_path}")
                return

            self._serve_file(full_path, head_only)

        def _send_text(self, code: int, text: str):
            body = text.encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _serve_file(self, full_path: str, head_only: bool):
            rng = self.headers.get("Range")
            actual_path = full_path
            encoding = None

            # Prefer precompressed .br if not a Range request and client accepts brotli
            if not rng:
                ae = self.headers.get("Accept-Encoding", "")
                if "br" in [t.strip().split(";")[0].lower() for t in ae.split(",")]:
                    br_candidate = full_path + ".br"
                    if os.path.isfile(br_candidate):
                        actual_path = br_candidate
                        encoding = "br"

            st = os.stat(actual_path)
            size = st.st_size
            mime = guess_mime(full_path)

            start, end = 0, max(0, size - 1)
            status = 200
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
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            self.send_header("Access-Control-Allow-Origin", "*")
            if encoding:
                self.send_header("Content-Encoding", encoding)
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            # Avoid caching sw.js / html aggressively during dev
            if full_path.endswith(("sw.js", ".html")):
                self.send_header("Cache-Control", "no-cache")
            else:
                self.send_header("Cache-Control", "public, max-age=3600")
            self.end_headers()

            if head_only or length == 0:
                return

            try:
                with open(actual_path, "rb") as f:
                    f.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = f.read(min(131072, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
            except (BrokenPipeError, ConnectionResetError):
                pass

    return HubHandler


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True


def main():
    parser = argparse.ArgumentParser(description="New Nintendo 2DS LL WebGame Hub Server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--bs-port", type=int, default=8790)
    args = parser.parse_args()

    hub_routes = [
        ("/games/eaglercraft", os.path.join(ROOT, "eaglercraft", "dist-pak")),
        ("/games/queens-casino", os.path.join(ROOT, "queens-casino", "dist-pak")),
        ("/games/softpal", os.path.join(ROOT, "softpal", "dist-pak")),
        ("/games/blacksouls", os.path.join(ROOT, "RGSS", "blacksouls", "dist-pak")),
        ("/", os.path.join(ROOT, "vue", "dist")),
    ]

    bs_routes = [
        ("/", os.path.join(ROOT, "RGSS", "blacksouls", "dist-pak")),
    ]

    hub_srv = ReusableThreadingHTTPServer((args.host, args.port), make_handler(hub_routes))

    bs_srv = None
    try:
        bs_srv = ReusableThreadingHTTPServer((args.host, args.bs_port), make_handler(bs_routes))
        bs_thread = threading.Thread(target=bs_srv.serve_forever, daemon=True)
        bs_thread.start()
        print(f"🗡  BLACK SOULS I & II Companion Origin       : http://{args.host}:{args.bs_port}/")
    except OSError:
        print(f"🗡  BLACK SOULS port {args.bs_port} already running — reusing existing origin.")

    print(f"🟩 New Nintendo 2DS LL Minecraft Edition Hub : http://{args.host}:{args.port}/")
    print("Press Ctrl+C to stop.")
    try:
        hub_srv.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down servers...")
        hub_srv.shutdown()
        if bs_srv:
            bs_srv.shutdown()


if __name__ == "__main__":
    main()
