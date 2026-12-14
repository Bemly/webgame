#!/usr/bin/env python3
"""Pack Queens Casino dist/ into a single Range-fetchable archive `queen.xip`
plus a minimal `index.html` + `sw.js` Service Worker loader (zero base64 bloat).

Binary layout of `queen.xip` (format QPK1):
  Bytes 0..4   : b"QPK1"
  Bytes 4..8   : uint32 LE — byte length of UTF-8 JSON index
  Bytes 8..12  : uint32 LE — entry count
  Bytes 12..16 : uint32 LE — reserved (0)
  Bytes 16..16+index_len : UTF-8 JSON:
      {"v": 1, "files": {"rel/path": [offset, length, mime], ...}}
  Bytes 16+index_len..EOF : concatenated raw file payloads (zero bloat)

Usage:
    python3 tools/pack_xip.py [--dist dist] [--out dist-pak] [--name queen.xip]
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DIST = ROOT_DIR / "dist"
DEFAULT_OUT = ROOT_DIR / "dist-pak"
DEFAULT_NAME = "queen.xip"

MAGIC = b"QPK1"
HEADER_SIZE = 16

MIME_MAP: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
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
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".otf": "font/otf",
    ".ttf": "font/ttf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}

SW_JS_TEMPLATE = r"""/* Queens Casino QPK1 (.xip) Range-streaming Service Worker */
'use strict';

const DEFAULT_PAK = __PAK_NAME_JSON__;
const MAGIC = 'QPK1';

let pakUrl = new URL(DEFAULT_PAK, self.registration.scope).href;
let indexPromise = null;
let indexMap = null;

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
  if (indexMap) return indexMap;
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
      indexMap = parsed.files || {};
      return indexMap;
    })().catch((err) => {
      indexPromise = null;
      throw err;
    });
  }
  return indexPromise;
}

self.addEventListener('install', (event) => {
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
      indexMap = null;
      indexPromise = null;
    }
    if (event.ports && event.ports[0]) {
      ensureIndex()
        .then((map) => event.ports[0].postMessage({ ok: true, count: Object.keys(map).length }))
        .catch((err) => event.ports[0].postMessage({ ok: false, error: String(err) }));
    }
  } else if (msg.type === 'PING' && event.ports && event.ports[0]) {
    ensureIndex()
      .then((map) => event.ports[0].postMessage({ ok: true, count: Object.keys(map).length, pakUrl }))
      .catch((err) => event.ports[0].postMessage({ ok: false, error: String(err) }));
  }
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET' && req.method !== 'HEAD') return;

  const url = new URL(req.url);
  const scopeUrl = new URL(self.registration.scope);
  if (url.origin !== scopeUrl.origin || !url.pathname.startsWith(scopeUrl.pathname)) {
    return;
  }

  let rel = decodeURIComponent(url.pathname.slice(scopeUrl.pathname.length));
  if (!rel || rel === 'index.html' || rel === 'sw.js' || rel === DEFAULT_PAK) {
    return;
  }

  event.respondWith(
    (async () => {
      const files = await ensureIndex();
      const entry = files[rel];
      if (!entry) {
        return fetch(req);
      }
      const [offset, length, mime] = entry;
      const body = req.method === 'HEAD' ? null : await fetchRange(pakUrl, offset, offset + length - 1);
      const isImmutable = /^(assets|images|scenes|sounds|fonts)\//.test(rel);
      return new Response(body, {
        status: 200,
        headers: {
          'Content-Type': mime || 'application/octet-stream',
          'Content-Length': String(length),
          'Cache-Control': isImmutable ? 'public, max-age=31536000, immutable' : 'no-cache',
        },
      });
    })()
  );
});
"""

INDEX_HTML_TEMPLATE = """<!doctype html>
<html>
  <head>
    <meta charset="UTF-8" />
    <title>Queens v1.4.0</title>
    <meta http-equiv="Content-Security-Policy" content="default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; media-src 'self' data: blob:; connect-src 'self' https: http: data: blob:; font-src 'self' data:;" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <link rel="icon" type="image/png" href="./favicon.png" />
    <style id="qc-pak-boot-style">
      #qc-pak-loader {
        position: fixed; inset: 0; display: flex; flex-direction: column;
        align-items: center; justify-content: center; gap: 10px;
        background: #12101a; color: #e8e2f0;
        font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif;
        z-index: 999999;
      }
      #qc-pak-loader .sub { font-size: 13px; color: #a79cb8; max-width: 520px; text-align: center; line-height: 1.5; }
      #qc-pak-loader .err { color: #ff8a8a; }
    </style>
  </head>
  <body>
    <div id="qc-pak-loader">
      <div>Queens Casino 正在挂载资源包…</div>
      <div class="sub" id="qc-pak-status">正在初始化 Service Worker 与 __PAK_NAME__ 索引</div>
    </div>
    <div id="window"></div>
    <script>
      (async function () {
        const statusEl = document.getElementById('qc-pak-status');
        const loaderEl = document.getElementById('qc-pak-loader');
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

        function loadCss(href) {
          return new Promise((resolve, reject) => {
            const link = document.createElement('link');
            link.rel = 'stylesheet';
            link.href = href;
            link.onload = resolve;
            link.onerror = () => reject(new Error('加载样式失败: ' + href));
            document.head.appendChild(link);
          });
        }

        function loadScript(src, isModule) {
          return new Promise((resolve, reject) => {
            const s = document.createElement('script');
            if (isModule) {
              s.type = 'module';
              s.crossOrigin = '';
            }
            s.src = src;
            s.onload = resolve;
            s.onerror = () => reject(new Error('加载脚本失败: ' + src));
            document.head.appendChild(s);
          });
        }

        try {
          const reg = await navigator.serviceWorker.register('./sw.js', { scope: './' });
          await navigator.serviceWorker.ready;
          if (!navigator.serviceWorker.controller) {
            await new Promise((resolve) => {
              navigator.serviceWorker.addEventListener('controllerchange', resolve, { once: true });
              if (reg.active) reg.active.postMessage({ type: 'CLAIM' });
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
          statusEl.textContent = '正在读取 ' + (customPak || '__PAK_NAME__') + ' 资源索引…';
          const res = await sendSW(
            worker,
            customPak ? { type: 'SET_PAK_URL', url: customPak } : { type: 'PING' }
          );
          if (!res || !res.ok) {
            throw new Error((res && res.error) || '无法读取资源包索引');
          }

          statusEl.textContent = '索引就绪（' + res.count + ' 个资源），正在启动游戏…';
          await Promise.all([loadCss('./web/shell.css'), loadCss('__CSS_PATH__')]);
          if (__HAS_PINNED__) {
            await loadScript('./web/pinned_save.js', false);
          }
          await loadScript('./web/shim.js', false);
          await loadScript('__JS_PATH__', true);
          await loadScript('./web/shell.js', false);

          if (loaderEl && loaderEl.parentNode) loaderEl.parentNode.removeChild(loaderEl);
          const st = document.getElementById('qc-pak-boot-style');
          if (st && st.parentNode) st.parentNode.removeChild(st);
        } catch (err) {
          showError('启动失败：' + (err && err.message ? err.message : String(err)));
          console.error('[queens-xip]', err);
        }
      })();
    </script>
  </body>
</html>
"""


def pack_xip(dist_dir: Path, out_dir: Path, pak_name: str) -> dict:
    if not dist_dir.is_dir() or not (dist_dir / "index.html").is_file():
        raise FileNotFoundError(f"Invalid dist directory (missing index.html): {dist_dir}")

    js_files = sorted((dist_dir / "assets").glob("index-*.js"))
    css_files = sorted((dist_dir / "assets").glob("index-*.css"))
    if len(js_files) != 1 or len(css_files) != 1:
        raise RuntimeError(f"Expected 1 index-*.js and 1 index-*.css in {dist_dir / 'assets'}")

    js_rel = "./" + js_files[0].relative_to(dist_dir).as_posix()
    css_rel = "./" + css_files[0].relative_to(dist_dir).as_posix()
    has_pinned = (dist_dir / "web" / "pinned_save.js").is_file()

    # Collect all files except index.html and .br sidecars
    entries: list[tuple[str, Path, int, str]] = []
    for root, dirs, files in os.walk(dist_dir):
        dirs.sort()
        for fn in sorted(files):
            if fn.endswith(".br"):
                continue
            p = Path(root) / fn
            rel = p.relative_to(dist_dir).as_posix()
            if rel == "index.html":
                continue
            ext = p.suffix.lower()
            mime = MIME_MAP.get(ext, "application/octet-stream")
            entries.append((rel, p, p.stat().st_size, mime))

    # Two-pass offset computation: first compute exact index JSON byte length
    # Use placeholder offsets of max width, then converge (takes 2 iterations)
    data_start = HEADER_SIZE
    for _ in range(4):
        files_index: dict[str, list] = {}
        cursor = data_start
        for rel, _p, sz, mime in entries:
            files_index[rel] = [cursor, sz, mime]
            cursor += sz
        index_bytes = json.dumps({"v": 1, "files": files_index}, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        next_start = HEADER_SIZE + len(index_bytes)
        if next_start == data_start:
            break
        data_start = next_start
    else:
        raise RuntimeError("Failed to converge QPK1 index offsets")

    out_dir.mkdir(parents=True, exist_ok=True)
    pak_path = out_dir / pak_name

    header = struct.pack("<4sIII", MAGIC, len(index_bytes), len(entries), 0)
    with pak_path.open("wb") as out:
        out.write(header)
        out.write(index_bytes)
        for rel, src_path, sz, _mime in entries:
            with src_path.open("rb") as inp:
                written = 0
                while True:
                    chunk = inp.read(1 << 20)
                    if not chunk:
                        break
                    out.write(chunk)
                    written += len(chunk)
            if written != sz:
                raise IOError(f"Size changed while packing {rel}: {written} != {sz}")

    # Write sw.js and index.html
    sw_text = SW_JS_TEMPLATE.replace("__PAK_NAME_JSON__", json.dumps(pak_name))
    (out_dir / "sw.js").write_text(sw_text, encoding="utf-8")

    html_text = (
        INDEX_HTML_TEMPLATE.replace("__PAK_NAME__", pak_name)
        .replace("__JS_PATH__", js_rel)
        .replace("__CSS_PATH__", css_rel)
        .replace("__HAS_PINNED__", "true" if has_pinned else "false")
    )
    (out_dir / "index.html").write_text(html_text, encoding="utf-8")

    return {
        "pak_path": pak_path,
        "pak_bytes": pak_path.stat().st_size,
        "file_count": len(entries),
        "index_bytes": len(index_bytes),
        "has_pinned": has_pinned,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Pack Queens Casino dist/ into single queen.xip archive + SW loader.")
    ap.add_argument("--dist", type=Path, default=DEFAULT_DIST)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--name", type=str, default=DEFAULT_NAME)
    args = ap.parse_args(argv)

    info = pack_xip(args.dist.resolve(), args.out.resolve(), args.name)
    print("\n=== Queens Casino XIP Pack Summary ===")
    print(f"Archive : {info['pak_path']} ({info['pak_bytes'] / 1024 / 1024:.2f} MB)")
    print(f"Entries : {info['file_count']} files (index {info['index_bytes'] / 1024:.1f} KB)")
    print(f"Pinned  : {'included (web/pinned_save.js)' if info['has_pinned'] else 'none'}")
    print(f"Loader  : {args.out.resolve() / 'index.html'} + sw.js")
    return 0


if __name__ == "__main__":
    sys.exit(main())
