#!/usr/bin/env python3
"""将 SoftPAL 游戏（frontend 公共引擎 + games/<slug>/）打包为单文件 QPK1 (.xip)
以及配套的极简 `index.html` + `sw.js` Service Worker 加载器（零 base64 膨胀）。

二进制布局（与 queens-casino QPK1 兼容）：
  Bytes 0..4   : b"QPK1"
  Bytes 4..8   : uint32 LE — UTF-8 JSON 索引长度
  Bytes 8..12  : uint32 LE — 条目数
  Bytes 12..16 : uint32 LE — 保留 (0)
  Bytes 16..16+index_len : UTF-8 JSON:
      {"v": 1, "game": "<slug>", "files": {"rel/path": [offset, length, mime, encoding], ...}}
  Bytes 16+index_len..EOF : 原始/预压文件字节首尾相接

特性：
- `sw.js` 完整支持 HTTP Range（206 Partial Content），`main.js` 对 `game.spk` 的分片拉取
  直接映射为对 `.xip` 对应字节区间的 Range 请求，无需拉整包、不占额外内存。
- 小文件（wasm/js/html/css）存入 `brotli -q 11` 预压流，`sw.js` 用浏览器原生
  `DecompressionStream('brotli')` 解压后返回（wasm 从 2.02 MB 压至 638 KB，整包零膨胀）。
- 仅 `index.html` + `sw.js` + `*.xip` 即可运行，也支持 `?pak=tenmao2.xip` 或远程 URL。

用法：
    python3 tools/pack_xip.py tenmao1 --name tenmao.xip --out dist-pak
    python3 tools/pack_xip.py tenmao2 --name tenmao2.xip --out dist-pak
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import subprocess
import sys
from pathlib import Path

SOFTPAL_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIR = SOFTPAL_DIR / "frontend"
GAMES_DIR = SOFTPAL_DIR / "games"
DEFAULT_OUT = SOFTPAL_DIR / "dist-pak"

MAGIC = b"QPK1"
HEADER_SIZE = 16

MIME_MAP: dict[str, str] = {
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

# 对这些文本/代码类条目（非 Range）做 brotli 预压，sw.js 解压后返回，节省 ~1.5 MB
BROTLI_EXTS = {".html", ".js", ".mjs", ".css", ".json", ".wasm"}

SW_JS_TEMPLATE = r"""/* SoftPAL QPK1 (.xip) Range-streaming Service Worker */
'use strict';

const DEFAULT_PAK = __PAK_NAME_JSON__;
const MAGIC = 'QPK1';

let pakUrl = new URL(DEFAULT_PAK, self.registration.scope).href;
let indexPromise = null;
let indexData = null;

function readUint32LE(view, offset) {
  return view.getUint32(offset, true);
}

async function fetchRange(url, start, end) {
  const res = await fetch(url, {
    headers: { Range: `bytes=${start}-${end}` },
    cache: 'default',
  });
  if (res.status !== 206 && res.status !== 200) {
    throw new Error(`Range ${start}-${end} failed with HTTP ${res.status}`);
  }
  const buf = await res.arrayBuffer();
  if (res.status === 200) {
    return buf.slice(start, end + 1);
  }
  return buf;
}

async function ensureIndex() {
  if (indexData) return indexData;
  if (!indexPromise) {
    indexPromise = (async () => {
      const hdrBuf = await fetchRange(pakUrl, 0, 15);
      const hdrBytes = new Uint8Array(hdrBuf);
      const magic = String.fromCharCode(hdrBytes[0], hdrBytes[1], hdrBytes[2], hdrBytes[3]);
      if (magic !== MAGIC) {
        throw new Error(`Invalid archive magic: ${magic}`);
      }
      const view = new DataView(hdrBuf);
      const indexLen = readUint32LE(view, 4);
      const idxBuf = await fetchRange(pakUrl, 16, 16 + indexLen - 1);
      const parsed = JSON.parse(new TextDecoder('utf-8').decode(idxBuf));
      indexData = {
        game: parsed.game || '',
        files: parsed.files || {},
      };
      return indexData;
    })().catch((err) => {
      indexPromise = null;
      throw err;
    });
  }
  return indexPromise;
}

self.addEventListener('install', () => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener('message', (event) => {
  const msg = event.data;
  if (!msg || typeof msg !== 'object') return;
  if (msg.type === 'SET_PAK_URL' && typeof msg.url === 'string' && msg.url) {
    const resolved = new URL(msg.url, self.registration.scope).href;
    if (resolved !== pakUrl) {
      pakUrl = resolved;
      indexData = null;
      indexPromise = null;
    }
    if (event.ports && event.ports[0]) {
      ensureIndex()
        .then((d) => event.ports[0].postMessage({ ok: true, game: d.game, count: Object.keys(d.files).length }))
        .catch((err) => event.ports[0].postMessage({ ok: false, error: String(err) }));
    }
  } else if (msg.type === 'PING' && event.ports && event.ports[0]) {
    ensureIndex()
      .then((d) => event.ports[0].postMessage({ ok: true, game: d.game, count: Object.keys(d.files).length, pakUrl }))
      .catch((err) => event.ports[0].postMessage({ ok: false, error: String(err) }));
  }
});

async function inflateBrotli(buf) {
  const ds = new DecompressionStream('brotli');
  const stream = new Blob([buf]).stream().pipeThrough(ds);
  return await new Response(stream).arrayBuffer();
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET' && req.method !== 'HEAD') return;

  const url = new URL(req.url);
  const scopeUrl = new URL(self.registration.scope);
  if (url.origin !== scopeUrl.origin || !url.pathname.startsWith(scopeUrl.pathname)) {
    return;
  }

  let rel = decodeURIComponent(url.pathname.slice(scopeUrl.pathname.length));
  if (!rel || rel === 'index.html' || rel === 'sw.js' || rel.endsWith('.xip')) {
    return;
  }

  event.respondWith(
    (async () => {
      const { files } = await ensureIndex();
      const entry = files[rel];
      if (!entry) {
        return fetch(req);
      }
      const [offset, length, mime, encoding] = entry;
      const rangeHeader = req.headers.get('Range');

      // 非压缩条目支持 HTTP Range（game.spk 核心分片路径）
      if (rangeHeader && !encoding) {
        const m = /^bytes=(\d*)-(\d*)$/.exec(rangeHeader.trim());
        if (m) {
          let start = 0;
          let end = length - 1;
          if (m[1]) {
            start = parseInt(m[1], 10);
            end = m[2] ? parseInt(m[2], 10) : length - 1;
          } else if (m[2]) {
            start = Math.max(0, length - parseInt(m[2], 10));
          }
          end = Math.min(end, length - 1);
          if (start > end || start >= length) {
            return new Response(null, {
              status: 416,
              headers: { 'Content-Range': `bytes */${length}` },
            });
          }
          const span = end - start + 1;
          const body = req.method === 'HEAD'
            ? null
            : await fetchRange(pakUrl, offset + start, offset + end);
          return new Response(body, {
            status: 206,
            headers: {
              'Content-Type': mime || 'application/octet-stream',
              'Content-Length': String(span),
              'Content-Range': `bytes ${start}-${end}/${length}`,
              'Accept-Ranges': 'bytes',
              'Cache-Control': 'no-cache',
            },
          });
        }
      }

      if (req.method === 'HEAD') {
        return new Response(null, {
          status: 200,
          headers: {
            'Content-Type': mime || 'application/octet-stream',
            'Accept-Ranges': encoding ? 'none' : 'bytes',
          },
        });
      }

      let body = await fetchRange(pakUrl, offset, offset + length - 1);
      if (encoding === 'br') {
        body = await inflateBrotli(body);
      }
      const isImmutable = rel.startsWith('pkg/');
      return new Response(body, {
        status: 200,
        headers: {
          'Content-Type': mime || 'application/octet-stream',
          'Content-Length': String(body.byteLength),
          'Accept-Ranges': encoding ? 'none' : 'bytes',
          'Cache-Control': isImmutable ? 'public, max-age=31536000, immutable' : 'no-cache',
        },
      });
    })()
  );
});
"""

INDEX_HTML_TEMPLATE = """<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <title>SoftPAL · 加载中</title>
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <style>
      html, body {
        margin: 0; height: 100%; background: #000; color: #e6e9f0;
        font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", system-ui, sans-serif;
      }
      #sena-pak-loader {
        position: fixed; inset: 0; display: flex; flex-direction: column;
        align-items: center; justify-content: center; gap: 10px;
        background: #0d1017;
      }
      #sena-pak-loader .sub { font-size: 13px; color: #8b93a7; max-width: 520px; text-align: center; line-height: 1.5; }
      #sena-pak-loader .err { color: #ff8a8a; }
    </style>
  </head>
  <body>
    <div id="sena-pak-loader">
      <div>SoftPAL 正在挂载单文件资源包…</div>
      <div class="sub" id="sena-pak-status">正在初始化 Service Worker</div>
    </div>
    <script>
      (async function () {
        const statusEl = document.getElementById('sena-pak-status');
        const showError = (msg) => {
          statusEl.className = 'sub err';
          statusEl.textContent = msg;
        };

        if (!('serviceWorker' in navigator)) {
          showError('当前环境不支持 Service Worker（请通过 https:// 或 http://localhost 访问）。');
          return;
        }

        function sendSW(worker, msg) {
          return new Promise((resolve, reject) => {
            const ch = new MessageChannel();
            ch.port1.onmessage = (e) => resolve(e.data);
            worker.postMessage(msg, [ch.port2]);
            setTimeout(() => reject(new Error('Service Worker 响应超时')), 15000);
          });
        }

        try {
          const reg = await navigator.serviceWorker.register('./sw.js', { scope: './' });
          await navigator.serviceWorker.ready;
          if (!navigator.serviceWorker.controller) {
            await new Promise((resolve) => {
              navigator.serviceWorker.addEventListener('controllerchange', resolve, { once: true });
              setTimeout(resolve, 1500);
            });
          }
          const worker = navigator.serviceWorker.controller || reg.active;
          if (!worker) {
            location.reload();
            return;
          }

          const params = new URLSearchParams(location.search);
          const customPak = params.get('pak');
          const pakLabel = customPak || '__PAK_NAME__';
          statusEl.textContent = '正在读取 ' + pakLabel + ' 索引…';
          const res = await sendSW(
            worker,
            customPak ? { type: 'SET_PAK_URL', url: customPak } : { type: 'PING' }
          );
          if (!res || !res.ok) {
            throw new Error((res && res.error) || '无法读取资源包索引');
          }

          const gameId = params.get('game') || res.game;
          statusEl.textContent = '索引就绪（' + res.count + ' 个文件），正在进入游戏…';
          location.replace('./app.html?game=' + encodeURIComponent(gameId));
        } catch (err) {
          showError('启动失败：' + (err && err.message ? err.message : String(err)));
          console.error('[softpal-xip]', err);
        }
      })();
    </script>
  </body>
</html>
"""


def brotli_compress(data: bytes) -> bytes:
    return subprocess.run(
        ["brotli", "-q", "11", "-c"],
        input=data,
        capture_output=True,
        check=True,
    ).stdout


def collect_payloads(game_slug: str) -> list[tuple[str, bytes, str, str]]:
    """Return list of (rel_path, bytes, mime, encoding)."""
    game_dir = GAMES_DIR / game_slug
    if not (game_dir / "game.json").is_file() or not (game_dir / "game.spk").is_file():
        raise FileNotFoundError(f"Missing game.json or game.spk in {game_dir}")

    # Frontend runtime files needed inside .xip
    items: list[tuple[str, Path]] = [
        ("app.html", FRONTEND_DIR / "index.html"),
        ("main.js", FRONTEND_DIR / "main.js"),
        ("style.css", FRONTEND_DIR / "style.css"),
        ("pkg/pal_vm.js", FRONTEND_DIR / "pkg" / "pal_vm.js"),
        ("pkg/pal_vm_bg.wasm", FRONTEND_DIR / "pkg" / "pal_vm_bg.wasm"),
        (f"games/{game_slug}/game.json", game_dir / "game.json"),
        (f"games/{game_slug}/game.spk", game_dir / "game.spk"),
    ]

    out: list[tuple[str, bytes, str, str]] = []
    for rel, path in items:
        if not path.is_file():
            raise FileNotFoundError(f"Missing required runtime file: {path}")
        ext = path.suffix.lower()
        mime = MIME_MAP.get(ext, "application/octet-stream")
        raw = path.read_bytes()
        encoding = ""
        if ext in BROTLI_EXTS:
            # Prefer pre-compressed .br sidecar if present and newer/equal
            br_sidecar = Path(str(path) + ".br")
            if br_sidecar.is_file() and br_sidecar.stat().st_mtime >= path.stat().st_mtime:
                compressed = br_sidecar.read_bytes()
            else:
                compressed = brotli_compress(raw)
            if len(compressed) < len(raw):
                raw = compressed
                encoding = "br"
        out.append((rel, raw, mime, encoding))
    return out


def pack_xip(game_slug: str, out_dir: Path, pak_name: str, write_loader: bool = True) -> dict:
    payloads = collect_payloads(game_slug)

    data_start = HEADER_SIZE
    for _ in range(5):
        files_index: dict[str, list] = {}
        cursor = data_start
        for rel, blob, mime, encoding in payloads:
            files_index[rel] = [cursor, len(blob), mime, encoding]
            cursor += len(blob)
        index_bytes = json.dumps(
            {"v": 1, "game": game_slug, "files": files_index},
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
        next_start = HEADER_SIZE + len(index_bytes)
        if next_start == data_start:
            break
        data_start = next_start
    else:
        raise RuntimeError("Failed to converge QPK1 index offsets")

    out_dir.mkdir(parents=True, exist_ok=True)
    pak_path = out_dir / pak_name
    header = struct.pack("<4sIII", MAGIC, len(index_bytes), len(payloads), 0)
    with pak_path.open("wb") as fh:
        fh.write(header)
        fh.write(index_bytes)
        for _rel, blob, _mime, _enc in payloads:
            fh.write(blob)

    if write_loader:
        (out_dir / "sw.js").write_text(
            SW_JS_TEMPLATE.replace("__PAK_NAME_JSON__", json.dumps(pak_name)),
            encoding="utf-8",
        )
        (out_dir / "index.html").write_text(
            INDEX_HTML_TEMPLATE.replace("__PAK_NAME__", pak_name),
            encoding="utf-8",
        )

    return {
        "pak_path": pak_path,
        "pak_bytes": pak_path.stat().st_size,
        "file_count": len(payloads),
        "index_bytes": len(index_bytes),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Pack SoftPAL game into a single QPK1 .xip archive + SW loader.")
    ap.add_argument("game", help="Game slug under softpal/games/ (e.g. tenmao1, tenmao2)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--name", type=str, default="", help="Output .xip filename (default: <game>.xip)")
    ap.add_argument("--no-loader", action="store_true", help="Do not overwrite index.html / sw.js")
    args = ap.parse_args(argv)

    pak_name = args.name or f"{args.game}.xip"
    info = pack_xip(args.game, args.out.resolve(), pak_name, write_loader=not args.no_loader)
    print(
        f"[xip] {info['pak_path']} | {info['pak_bytes'] / 1048576:.2f} MiB "
        f"({info['file_count']} files, index {info['index_bytes']} B)"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
