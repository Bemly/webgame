#!/usr/bin/env python3
"""Static dev server for the URGE WASM prototype.

Features:
- Serves web/ at `/` and read-only staged game assets at `/assets/`
- COOP/COEP headers (`same-origin` / `require-corp`) for crossOriginIsolated=true
- Correct MIME types (`.wasm`, `.js`, `.webp`, `.opus`, `.ogg`, `.ttf`, etc.)
- `Accept-Ranges: bytes` + HTTP 206 Partial Content support
- Automatic `.br` content negotiation for precompressed engine files
- Optional `--tls-cert` / `--tls-key` for LAN HTTPS (mobile WebGPU)
"""

import argparse
import http.server
import mimetypes
import os
import pathlib
import re
import ssl
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent
WEB_DIR = ROOT / "web"
DEFAULT_ASSETS_DIR = ROOT.parent / "games" / "bs1-staged"

EXTRA_MIMES = {
    ".wasm": "application/wasm",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".avfd": "application/octet-stream",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".ttc": "font/collection",
    ".rvdata2": "application/octet-stream",
    ".rvdata": "application/octet-stream",
    ".ini": "text/plain; charset=utf-8",
}

RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


def make_handler(web_dir: pathlib.Path, assets_dir: pathlib.Path, mapping_file: pathlib.Path | None = None):
    web_root = web_dir.resolve()
    assets_root = assets_dir.resolve()
    mapping_target = mapping_file.resolve() if mapping_file else None

    class UrgeHandler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt, *args):
            # Keep logs concise
            if os.environ.get("URGE_SERVER_QUIET") == "1":
                return
            super().log_message(fmt, *args)

        def _resolve_target(self) -> tuple[pathlib.Path | None, bool]:
            parsed = urllib.parse.urlsplit(self.path)
            raw_path = urllib.parse.unquote(parsed.path)
            if raw_path in ("/", "/Game.html"):
                raw_path = "/index.html"

            if raw_path == "/async_mapping.js" and mapping_target is not None:
                return (mapping_target, True) if mapping_target.is_file() else (None, False)

            if raw_path.startswith("/assets/"):
                rel = raw_path[len("/assets/"):]
                base = assets_root
                allow_precompressed = True
            else:
                rel = raw_path.lstrip("/")
                base = web_root
                allow_precompressed = True

            # Prevent path traversal
            candidate = (base / rel).resolve()
            try:
                candidate.relative_to(base)
            except ValueError:
                return None, False
            if not candidate.is_file():
                return None, False
            return candidate, allow_precompressed

        def _guess_mime(self, path: pathlib.Path) -> str:
            ext = path.suffix.lower()
            if ext in EXTRA_MIMES:
                return EXTRA_MIMES[ext]
            guessed, _ = mimetypes.guess_type(str(path))
            return guessed or "application/octet-stream"

        def _send_common_headers(self, content_type: str, encoding: str | None):
            self.send_header("Content-Type", content_type)
            if encoding:
                self.send_header("Content-Encoding", encoding)
                self.send_header("Vary", "Accept-Encoding")
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cross-Origin-Opener-Policy", "same-origin")
            self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("Cache-Control", "no-cache")

        def _serve(self, head_only: bool):
            target, allow_precompressed = self._resolve_target()
            if target is None:
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            content_type = self._guess_mime(target)
            encoding = None
            serve_path = target

            range_hdr = self.headers.get("Range")
            if allow_precompressed and not range_hdr:
                ae = self.headers.get("Accept-Encoding", "")
                if "br" in ae and target.with_name(target.name + ".br").is_file():
                    serve_path = target.with_name(target.name + ".br")
                    encoding = "br"

            file_size = serve_path.stat().st_size
            start = 0
            end = file_size - 1
            status = 200

            if range_hdr:
                m = RANGE_RE.match(range_hdr.strip())
                if not m:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                s_str, e_str = m.groups()
                if s_str == "" and e_str == "":
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if s_str == "":
                    suffix = int(e_str)
                    start = max(0, file_size - suffix)
                    end = file_size - 1
                else:
                    start = int(s_str)
                    end = int(e_str) if e_str else file_size - 1
                if start >= file_size or end < start:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{file_size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                end = min(end, file_size - 1)
                status = 206

            length = max(0, end - start + 1) if file_size > 0 else 0
            self.send_response(status)
            self._send_common_headers(content_type, encoding)
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{file_size}")
            self.send_header("Content-Length", str(length))
            self.end_headers()

            if head_only or length == 0:
                return

            with serve_path.open("rb") as f:
                if start:
                    f.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = f.read(min(65536, remaining))
                    if not chunk:
                        break
                    try:
                        self.wfile.write(chunk)
                    except (BrokenPipeError, ConnectionResetError):
                        break
                    remaining -= len(chunk)

        def do_GET(self):
            self._serve(head_only=False)

        def do_HEAD(self):
            self._serve(head_only=True)

    return UrgeHandler


def main():
    parser = argparse.ArgumentParser(description="URGE WASM local dev server")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8781)
    parser.add_argument("--web", type=pathlib.Path, default=WEB_DIR)
    parser.add_argument("--assets", type=pathlib.Path, default=DEFAULT_ASSETS_DIR)
    parser.add_argument("--mapping", type=pathlib.Path, default=None,
                        help="Override /async_mapping.js with a specific mapping file")
    parser.add_argument("--tls-cert", type=pathlib.Path, default=None)
    parser.add_argument("--tls-key", type=pathlib.Path, default=None)
    args = parser.parse_args()

    handler = make_handler(args.web, args.assets, args.mapping)
    httpd = http.server.ThreadingHTTPServer((args.host, args.port), handler)
    scheme = "http"
    if args.tls_cert and args.tls_key:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(certfile=str(args.tls_cert), keyfile=str(args.tls_key))
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        scheme = "https"

    print(f"[proto-urge] Serving {args.web} + /assets -> {args.assets}")
    print(f"[proto-urge] Listening on {scheme}://{args.host}:{args.port}/", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
