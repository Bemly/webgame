#!/usr/bin/env python3
"""纯静态开发服务器（HTTPS + HTTP Range）。

前端通过 game.spk 的 Range 分片拉资源，OPFS 缓存要求 secure context，
所以这里默认走 HTTPS（局域网手机访问也算安全上下文）。

用法:
    python3 server.py [端口] [--host 0.0.0.0] [--http]

证书：frontend/.certs/server.{crt,key}，用 scripts/gen-cert.sh 生成。
"""
from __future__ import annotations

import json
import os
import re
import socket
import ssl
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

WEB_ROOT = os.path.dirname(os.path.abspath(__file__))
GAMES_ROOT = os.path.abspath(os.path.join(WEB_ROOT, "..", "games"))
CERT_DIR = os.path.join(WEB_ROOT, ".certs")

_argv = sys.argv[1:]
HOST = "0.0.0.0"
USE_TLS = "--http" not in _argv
for _i, _arg in enumerate(_argv):
    if _arg == "--host" and _i + 1 < len(_argv):
        HOST = _argv[_i + 1]
    elif _arg.startswith("--host="):
        HOST = _arg.split("=", 1)[1]
_port = next((a for a in _argv if a.isdigit()), None)
PORT = int(_port) if _port else 8123
SCHEME = "https" if USE_TLS else "http"

MIME = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".wasm": "application/wasm",
    ".ttf": "font/ttf",
    ".png": "image/png",
    ".avif": "image/avif",
    ".ico": "image/x-icon",
    ".spk": "application/octet-stream",
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "SenaStatic/1.0"

    def log_message(self, fmt: str, *args) -> None:
        pass

    def send_plain(self, status: int, body: bytes, ctype: str = "text/plain; charset=utf-8") -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def serve_file(self, path: str) -> None:
        rng = self.headers.get("Range")
        encoding = None
        actual_path = path
        # 非 Range 请求且非 .spk 时，优先返回同目录预压的 .br 文件（如 pal_vm_bg.wasm.br）
        if not rng and not path.lower().endswith(".spk"):
            ae = self.headers.get("Accept-Encoding", "")
            if "br" in [tok.strip().split(";")[0].lower() for tok in ae.split(",")]:
                br_path = path + ".br"
                if os.path.isfile(br_path):
                    actual_path = br_path
                    encoding = "br"

        try:
            size = os.path.getsize(actual_path)
        except OSError:
            self.send_plain(404, b"not found")
            return

        start, end = 0, size - 1
        status = 200
        if rng:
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

        length = end - start + 1
        self.send_response(status)
        self.send_header("Content-Type", MIME.get(os.path.splitext(path)[1].lower(),
                                                   "application/octet-stream"))
        self.send_header("Content-Length", str(length))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Cache-Control", "no-cache")
        if encoding:
            self.send_header("Content-Encoding", encoding)
            self.send_header("Vary", "Accept-Encoding")
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.end_headers()
        if self.command == "HEAD":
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

    def serve_games_index(self) -> None:
        games = []
        if os.path.isdir(GAMES_ROOT):
            for entry in sorted(os.listdir(GAMES_ROOT)):
                if entry.startswith("."):
                    continue
                mf_path = os.path.join(GAMES_ROOT, entry, "game.json")
                if not os.path.isfile(mf_path):
                    continue
                try:
                    mf = json.load(open(mf_path, encoding="utf-8"))
                    games.append({
                        "id": entry,
                        "title": mf.get("title") or entry,
                        "packed": mf.get("packed", 0),
                        "raw": mf.get("raw", 0),
                        "version": mf.get("version", ""),
                        "nls": mf.get("nls", ""),
                    })
                except (OSError, ValueError):
                    pass
        body = json.dumps(games, ensure_ascii=False).encode("utf-8")
        self.send_plain(200, body, "application/json; charset=utf-8")

    def do_GET(self) -> None:
        path = unquote(urlparse(self.path).path)
        rel = path.lstrip("/") or "index.html"
        if rel == "games/index.json":
            self.serve_games_index()
            return
        if rel.startswith("games/"):
            sub = rel[len("games/"):]
            full = os.path.abspath(os.path.join(GAMES_ROOT, sub))
            if not full.startswith(GAMES_ROOT + os.sep) or not os.path.isfile(full):
                self.send_plain(404, b"not found")
                return
            self.serve_file(full)
            return
        full = os.path.abspath(os.path.join(WEB_ROOT, rel))
        if not full.startswith(WEB_ROOT + os.sep) and full != WEB_ROOT:
            self.send_plain(403, b"forbidden")
            return
        if os.path.isdir(full):
            full = os.path.join(full, "index.html")
        if not os.path.isfile(full):
            self.send_plain(404, b"not found")
            return
        self.serve_file(full)


def lan_addresses() -> list[str]:
    """枚举能用于局域网访问的本机 IPv4（不依赖 psutil）。"""
    found: list[str] = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        probe.settimeout(0.2)
        probe.connect(("8.8.8.8", 80))
        found.append(probe.getsockname()[0])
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


def main() -> None:
    print(f"[sena-static] 根目录: {WEB_ROOT}")
    if HOST in ("0.0.0.0", ""):
        print(f"[sena-static] 本机:   {SCHEME}://localhost:{PORT}/")
        for address in lan_addresses():
            print(f"[sena-static] 局域网: {SCHEME}://{address}:{PORT}/")
        print("[sena-static] 手机与电脑需在同一局域网；证书警告选「继续访问」即可。")
    else:
        print(f"[sena-static] 打开 {SCHEME}://{HOST}:{PORT}/")

    httpd = ThreadingHTTPServer((HOST, PORT), Handler)
    if USE_TLS:
        cert = os.path.join(CERT_DIR, "server.crt")
        key = os.path.join(CERT_DIR, "server.key")
        if not (os.path.isfile(cert) and os.path.isfile(key)):
            sys.exit("[sena-static] 缺少证书：先运行 scripts/gen-cert.sh（或加 --http 走明文）")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(cert, key)
        httpd.socket = context.wrap_socket(httpd.socket, server_side=True)
    httpd.serve_forever()


if __name__ == "__main__":
    main()
