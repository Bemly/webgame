#!/usr/bin/env python3
"""Eaglercraft 浏览器版静态服务器（纯标准库 ThreadingHTTPServer）。

默认服务 eaglercraft/dist-pak/（.xip 单文件版），也支持局域网访问、完善 MIME 类型、
静态资源缓存与 HTTP Range / 206 / ETag —— sw.js 靠 Range 只读 .xip 里需要的字节区间。

用法:
    python3 web/server.py [--host 0.0.0.0] [--port 8080] [--dir dist-pak]
    python3 web/server.py --dir dist          # 散文件版
"""
from __future__ import annotations

import argparse
import os
import re
import socket
import ssl
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

DEFAULT_ROOT = os.path.abspath(
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "dist-pak")
)

MIME: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".svg": "image/svg+xml",
    ".ico": "image/x-icon",
    ".mp3": "audio/mpeg",
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".otf": "font/otf",
    ".ttf": "font/ttf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".txt": "text/plain; charset=utf-8",
    ".wasm": "application/wasm",
    ".br": "application/octet-stream",
    ".epk": "application/octet-stream",
    ".xip": "application/octet-stream",
}

FONT_EXTS = {".otf", ".ttf", ".woff", ".woff2"}
# 页面里的 .epk / .wasm.br 请求都带 ?v=<build hash>，可以放心长期缓存
LONG_CACHE_EXTS = {".epk", ".br", ".wasm", ".png", ".jpg", ".jpeg", ".webp", ".avif", ".ogg", ".mp3", ".wav"}


def cache_control_for(url_path: str, ext: str) -> str:
    norm = "/" + url_path.lstrip("/")
    # 引导页 / SW / 引擎脚本：重新打包后文件名不变，必须 revalidate（ETag）
    if norm in ("/", "/index.html", "/sw.js", "/game.html") or ext == ".js":
        return "no-cache"
    # 单包本体由 sw.js 里的 ?v=<sha12> 版本化，长缓存避免每次重下 53 MB
    if ext == ".xip":
        return "public, max-age=86400"
    if norm.startswith("/fonts/") or ext in FONT_EXTS or ext in LONG_CACHE_EXTS:
        return "public, max-age=31536000, immutable"
    return "no-cache"


class ReusableThreadingHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def make_handler(web_root: str) -> type[BaseHTTPRequestHandler]:
    root_abs = os.path.abspath(web_root)

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        server_version = "EaglercraftStatic/1.0"

        def log_message(self, fmt: str, *args) -> None:
            pass

        def send_plain(
            self, status: int, body: bytes, ctype: str = "text/plain; charset=utf-8"
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def serve_file(self, full_path: str, url_path: str) -> None:
            ext = os.path.splitext(full_path)[1].lower()
            rng = self.headers.get("Range")
            encoding = None
            actual_path = full_path

            # 非 Range 请求时，若存在同目录预压 .br 文件且客户端支持 brotli 则优先返回
            if not rng:
                ae = self.headers.get("Accept-Encoding", "")
                tokens = [tok.strip().split(";")[0].lower() for tok in ae.split(",")]
                if "br" in tokens:
                    br_path = full_path + ".br"
                    if os.path.isfile(br_path):
                        actual_path = br_path
                        encoding = "br"

            try:
                st = os.stat(actual_path)
            except OSError:
                self.send_plain(404, b"not found")
                return

            size = st.st_size
            etag = f'W/"{st.st_mtime_ns:x}-{size:x}{"-br" if encoding else ""}"'
            cache_ctrl = cache_control_for(url_path, ext)

            if not rng and self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", cache_ctrl)
                if encoding:
                    self.send_header("Vary", "Accept-Encoding")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return

            start, end = 0, max(size - 1, 0)
            status = 200
            if rng and size > 0:
                m = re.match(r"bytes=(\d*)-(\d*)$", rng.strip())
                if m:
                    first, last = m.group(1), m.group(2)
                    if first:
                        start = int(first)
                        end = int(last) if last else size - 1
                    elif last:
                        start = max(0, size - int(last))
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
            self.send_header(
                "Content-Type", MIME.get(ext, "application/octet-stream")
            )
            self.send_header("Content-Length", str(length))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Cache-Control", cache_ctrl)
            self.send_header("ETag", etag)
            if encoding:
                self.send_header("Content-Encoding", encoding)
                self.send_header("Vary", "Accept-Encoding")
            if status == 206:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()

            if self.command == "HEAD" or length == 0:
                return

            with open(actual_path, "rb") as fh:
                fh.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = fh.read(min(1 << 20, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)

        def do_HEAD(self) -> None:
            self.do_GET()

        def do_GET(self) -> None:
            url_path = unquote(urlparse(self.path).path)
            rel = url_path.lstrip("/") or "index.html"
            full = os.path.abspath(os.path.join(root_abs, rel))
            try:
                common = os.path.commonpath([root_abs, full])
            except ValueError:
                self.send_plain(403, b"forbidden")
                return
            if common != root_abs:
                self.send_plain(403, b"forbidden")
                return
            if os.path.isdir(full):
                full = os.path.join(full, "index.html")
                url_path = "/" + os.path.relpath(full, root_abs).replace(os.sep, "/")
            if not os.path.isfile(full):
                print(f"[eaglercraft-web] 404 {url_path}", flush=True)
                self.send_plain(404, b"not found")
                return
            self.serve_file(full, url_path)

    return Handler


def lan_addresses() -> list[str]:
    """枚举可用于局域网访问的本机 IPv4 地址（仅使用标准库）。"""
    found: list[str] = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.settimeout(0.2)
        probe.connect(("8.8.8.8", 80))
        ip = probe.getsockname()[0]
        if ip and not ip.startswith("127."):
            found.append(ip)
        probe.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            address = info[4][0]
            if address not in found and not address.startswith("127."):
                found.append(address)
    except OSError:
        pass
    return found


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Eaglercraft 浏览器版静态资源服务器",
    )
    parser.add_argument(
        "--host",
        default="0.0.0.0",
        help="监听地址（默认: 0.0.0.0）",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8791,
        help="监听端口（默认: 8791）",
    )
    parser.add_argument(
        "--dir",
        dest="directory",
        default=DEFAULT_ROOT,
        help=f"静态文件根目录（默认: {DEFAULT_ROOT}）",
    )
    parser.add_argument(
        "--https",
        action="store_true",
        help="启用 HTTPS（自动复用或生成本地自签名证书）",
    )
    parser.add_argument(
        "--cert",
        default=None,
        help="TLS 证书路径（.crt/.pem）",
    )
    parser.add_argument(
        "--key",
        default=None,
        help="TLS 私钥路径（.key）",
    )
    return parser.parse_args(argv)


def ensure_tls_cert(cert_arg: str | None, key_arg: str | None) -> tuple[str, str]:
    if cert_arg and key_arg:
        return os.path.abspath(cert_arg), os.path.abspath(key_arg)
    here = os.path.dirname(os.path.abspath(__file__))
    candidates = [
        (os.path.join(here, ".certs", "server.crt"), os.path.join(here, ".certs", "server.key")),
        (os.path.abspath(os.path.join(here, "..", "..", "softpal", "frontend", ".certs", "server.crt")),
         os.path.abspath(os.path.join(here, "..", "..", "softpal", "frontend", ".certs", "server.key"))),
    ]
    for c, k in candidates:
        if os.path.isfile(c) and os.path.isfile(k):
            return c, k
    cert_dir = os.path.join(here, ".certs")
    os.makedirs(cert_dir, exist_ok=True)
    cert_path = os.path.join(cert_dir, "server.crt")
    key_path = os.path.join(cert_dir, "server.key")
    sans = ["DNS:localhost", "IP:127.0.0.1"] + [f"IP:{ip}" for ip in lan_addresses()]
    subprocess.run(
        [
            "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
            "-keyout", key_path, "-out", cert_path, "-days", "365",
            "-subj", "/CN=localhost",
            "-addext", f"subjectAltName={','.join(sans)}",
        ],
        check=True,
        capture_output=True,
    )
    return cert_path, key_path


def main(argv: list[str] | None = None) -> None:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    web_root = os.path.abspath(args.directory)

    if not os.path.isdir(web_root) or not os.path.isfile(
        os.path.join(web_root, "index.html")
    ):
        sys.exit(
            f"[eaglercraft-web] 静态目录无效或缺少 index.html: {web_root}\n"
            "[eaglercraft-web] 请先运行: python3 tools/pack_xip.py"
        )

    handler_cls = make_handler(web_root)
    httpd = ReusableThreadingHTTPServer((args.host, args.port), handler_cls)
    scheme = "http"
    if args.https or (args.cert and args.key):
        cert_path, key_path = ensure_tls_cert(args.cert, args.key)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_cert_chain(cert_path, key_path)
        httpd.socket = ctx.wrap_socket(httpd.socket, server_side=True)
        scheme = "https"
        print(f"[eaglercraft-web] 证书:   {cert_path}", flush=True)

    print(f"[eaglercraft-web] 根目录: {web_root}", flush=True)
    if args.host in ("0.0.0.0", ""):
        print(f"[eaglercraft-web] 本机:   {scheme}://localhost:{args.port}/", flush=True)
        for address in lan_addresses():
            print(f"[eaglercraft-web] 局域网: {scheme}://{address}:{args.port}/", flush=True)
    else:
        print(f"[eaglercraft-web] 访问:   {scheme}://{args.host}:{args.port}/", flush=True)

    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[eaglercraft-web] 服务已停止。", flush=True)
    finally:
        httpd.server_close()


if __name__ == "__main__":
    main()
