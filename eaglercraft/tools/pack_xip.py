#!/usr/bin/env python3
"""把 Eaglercraft 浏览器构建（dist/ 散文件）打包成单文件 QPK2 (.xip)。

产物（默认 dist-pak/）：
    eaglercraft.xip     全部资源（*.epk / *.wasm.br / worker-bootstrap.js / 页面壳）
    sw.js               Service Worker：Range 读 .xip + DecompressionStream('brotli') 解条目
    index.html          引导页：注册 SW → 挂载资源层 → replace 到包内 game.html

二进制布局（与 queens-casino 的 QPK2 兼容，本作无图像所以没有 AVFP 差分条目）：
    Bytes 0..4    b"QPK2"
    Bytes 4..8    uint32 LE — brotli-11 压缩后的 UTF-8 JSON 索引长度
    Bytes 8..12   uint32 LE — 条目数
    Bytes 12..16  uint32 LE — flags（bit 0 = 1 → 索引本身已 brotli 压缩）
    Bytes 16..    brotli JSON：{"v":2,"files":{"rel/path":[offset, length, mime, method]}}
    ...           payload 首尾相接（method 0 = 原样字节，2 = brotli 流，SW 解压后返回）

页面一行都不用改：
  - dist/index.html 以 `game.html` 为键入包，磁盘上的 index.html 只是引导页；SW 接管后
    把导航请求 `/game.html` 换成包内页面，页面里的相对请求（assets.epk?...、
    classes.wasm.br?...、worker-bootstrap.js）都按 rel path 命中同一条目表。
  - `*.wasm.br` 以 method 0 原样入包，页面自己的 brotliFetch 负责 DecompressionStream。
  - 额外别名条目 `classes.wasm` 指向同一份 blob 并标 method 2，让 index.html 里
    TeaVM.wasmGC.load("classes.wasm") 的兜底路径也能命中（SHA-256 去重后零字节成本）。

EPK 是 zip 容器，实测 `brotli -q 11` 收益 0.0%，因此一律原样存 —— 顺带保住 HTTP Range。

体积红线：单包必须 ≤ dist/ 散文件之和。条目只在省 ≥2% 时才转 brotli，其余原样存，
新增开销只有 16 字节头 + brotli 索引；main() 结尾实测比对，变大直接 exit 1。

用法：
    python3 tools/pack_xip.py
    python3 tools/pack_xip.py --dist dist --out dist-pak --name eaglercraft.xip
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DIST = ROOT_DIR / "dist"
DEFAULT_OUT = ROOT_DIR / "dist-pak"
DEFAULT_NAME = "eaglercraft.xip"

MAGIC = b"QPK2"
HEADER_SIZE = 16
METHOD_RAW = 0
METHOD_BROTLI = 2

SKIP_FILENAMES = {".DS_Store", "desktop.ini", "Thumbs.db"}
PAGE_ENTRY_NAME = "game.html"

MIME_MAP: dict[str, str] = {
    ".html": "text/html; charset=utf-8",
    ".htm": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".wasm": "application/wasm",
    ".epk": "application/octet-stream",
    ".br": "application/octet-stream",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".ico": "image/x-icon",
    ".svg": "image/svg+xml",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}

# 只压文本/代码类：*.wasm.br 本身已是 brotli 流、*.epk 是 zip 容器（实测 q11 省 0.0%），
# 都不在候选里，原样入包才能既不变大又保住 HTTP Range。
BROTLI_ELIGIBLE_EXTS = {".html", ".htm", ".js", ".mjs", ".css", ".json", ".txt", ".wasm", ".svg", ".xml"}
BR_MIN_BYTES = 256
BR_MIN_RATIO = 0.98  # 至少省 2% 才值得压


def mime_for(rel: str) -> str:
    return MIME_MAP.get(Path(rel).suffix.lower(), "application/octet-stream")


SW_JS_TEMPLATE = r"""/* Eaglercraft QPK2 (.xip) Range + Brotli Service Worker */
'use strict';

const DEFAULT_PAK = __PAK_NAME_JSON__;
const PAK_VERSION = __PAK_VERSION_JSON__;
const MAGIC = 'QPK2';
const METHOD_RAW = 0;
const METHOD_BROTLI = 2;
const IMMUTABLE_RE = /\.(epk|wasm|br|png|jpg|jpeg|gif|webp|avif|ttf|otf|woff2?)$/i;

let pakUrl = new URL(DEFAULT_PAK + '?v=' + PAK_VERSION, self.registration.scope).href;
let indexPromise = null;
let indexMap = null;

function readUint32LE(view, offset) {
  return view.getUint32(offset, true);
}

async function fetchRange(url, start, end) {
  const res = await fetch(url, { headers: { Range: `bytes=${start}-${end}` }, cache: 'default' });
  if (res.status !== 206 && res.status !== 200) {
    throw new Error(`Range ${start}-${end} failed with HTTP ${res.status}`);
  }
  const buf = await res.arrayBuffer();
  return res.status === 200 ? buf.slice(start, end + 1) : buf;
}

async function inflate(buf) {
  if (typeof DecompressionStream !== 'function') {
    throw new Error("Browser lacks DecompressionStream('brotli') — needs Firefox 137+ / Zen");
  }
  return await new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('brotli'))).arrayBuffer();
}

async function ensureIndex() {
  if (indexMap) return indexMap;
  if (!indexPromise) {
    indexPromise = (async () => {
      const hdrBuf = await fetchRange(pakUrl, 0, 15);
      const hdrBytes = new Uint8Array(hdrBuf);
      const magic = String.fromCharCode(hdrBytes[0], hdrBytes[1], hdrBytes[2], hdrBytes[3]);
      if (magic !== MAGIC) throw new Error(`Invalid archive magic: ${magic}`);
      const view = new DataView(hdrBuf);
      const indexLen = readUint32LE(view, 4);
      const flags = readUint32LE(view, 12);
      let idxBuf = await fetchRange(pakUrl, 16, 16 + indexLen - 1);
      if (flags & 1) idxBuf = await inflate(idxBuf);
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

function parseRange(header, size) {
  const m = /^bytes=(\d*)-(\d*)$/.exec(String(header).trim());
  if (!m) return null;
  let start = 0;
  let end = size - 1;
  if (m[1]) {
    start = parseInt(m[1], 10);
    if (m[2]) end = parseInt(m[2], 10);
  } else if (m[2]) {
    start = Math.max(0, size - parseInt(m[2], 10));
  }
  end = Math.min(end, size - 1);
  if (start > end || start >= size) return { error: true };
  return { start, end };
}

function partial(start, end, size, mime, body) {
  return new Response(body, {
    status: 206,
    headers: {
      'Content-Type': mime || 'application/octet-stream',
      'Content-Length': body ? String(body.byteLength) : String(end - start + 1),
      'Content-Range': `bytes ${start}-${end}/${size}`,
      'Accept-Ranges': 'bytes',
      'Cache-Control': 'no-cache',
    },
  });
}

function full(mime, body, rel) {
  const headers = {
    'Content-Type': mime || 'application/octet-stream',
    'Accept-Ranges': 'bytes',
    'Cache-Control': IMMUTABLE_RE.test(rel) ? 'public, max-age=31536000, immutable' : 'no-cache',
  };
  if (body) headers['Content-Length'] = String(body.byteLength);
  return new Response(body, { status: 200, headers });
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

async function entryPlain(entry) {
  const [offset, length, , method] = entry;
  const raw = await fetchRange(pakUrl, offset, offset + length - 1);
  return method === METHOD_BROTLI ? await inflate(raw) : raw;
}

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET' && req.method !== 'HEAD') return;

  const url = new URL(req.url);
  const scopeUrl = new URL(self.registration.scope);
  if (url.origin !== scopeUrl.origin || !url.pathname.startsWith(scopeUrl.pathname)) return;

  const rel = decodeURIComponent(url.pathname.slice(scopeUrl.pathname.length));
  if (!rel || rel === 'index.html' || rel === 'sw.js' || rel.endsWith('.xip')) return;

  event.respondWith(
    (async () => {
      const files = await ensureIndex();
      const entry = files[rel];
      if (!entry) return fetch(req);

      const [offset, length, mime, method] = entry;
      const rangeHeader = req.headers.get('Range');

      if (method === METHOD_RAW) {
        // 原样条目（*.epk / *.wasm.br）按存储字节直接切片，不用整包进内存
        const range = rangeHeader ? parseRange(rangeHeader, length) : null;
        if (range && range.error) {
          return new Response(null, { status: 416, headers: { 'Content-Range': `bytes */${length}` } });
        }
        if (range) {
          const buf = req.method === 'HEAD' ? null : await fetchRange(pakUrl, offset + range.start, offset + range.end);
          return partial(range.start, range.end, length, mime, buf);
        }
        if (req.method === 'HEAD') {
          return new Response(null, { status: 200, headers: { 'Content-Type': mime || 'application/octet-stream', 'Content-Length': String(length), 'Accept-Ranges': 'bytes', 'Cache-Control': 'no-cache' } });
        }
        return full(mime, await fetchRange(pakUrl, offset, offset + length - 1), rel);
      }

      // brotli 条目要先解压，Range 才按明文偏移算
      const plain = await entryPlain(entry);
      const total = plain.byteLength;
      const range = rangeHeader ? parseRange(rangeHeader, total) : null;
      if (range && range.error) {
        return new Response(null, { status: 416, headers: { 'Content-Range': `bytes */${total}` } });
      }
      if (range) return partial(range.start, range.end, total, mime, plain.slice(range.start, range.end + 1));
      if (req.method === 'HEAD') {
        return new Response(null, { status: 200, headers: { 'Content-Type': mime || 'application/octet-stream', 'Content-Length': String(total), 'Accept-Ranges': 'bytes', 'Cache-Control': 'no-cache' } });
      }
      return full(mime, plain, rel);
    })()
  );
});
"""

INDEX_HTML_TEMPLATE = """<!doctype html>
<html lang="zh-CN">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Eaglercraft 26.2 · Web</title>
    <style>
      html, body { margin: 0; height: 100%; background: #0b0b0d; color: #ddd;
        font: 15px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Noto Sans CJK SC", sans-serif; }
      .box { position: fixed; inset: 0; display: flex; flex-direction: column;
        align-items: center; justify-content: center; gap: 8px; text-align: center; padding: 0 24px; }
      h1 { margin: 0 0 4px; font-size: 19px; font-weight: 600; color: #eee; }
      p { margin: 0; color: #9a9aa2; font-size: 13px; }
      code { color: #c8b273; font-size: 12px; }
      .err { color: #e06c6c; }
    </style>
  </head>
  <body>
    <div class="box">
      <h1>Eaglercraft 26.2</h1>
      <p id="ec-pak-status">正在初始化离线资源层…</p>
      <p><code>__PAK_NAME__</code> · 条目级 Brotli + Range</p>
    </div>
    <script>
      (async function () {
        var statusEl = document.getElementById('ec-pak-status');
        var fail = function (msg) {
          statusEl.className = 'err';
          statusEl.textContent = msg;
        };
        if (!('serviceWorker' in navigator)) {
          fail('此浏览器不支持 Service Worker，无法从 .xip 读取资源（请通过 https:// 或 http://localhost 访问）。');
          return;
        }
        try {
          new DecompressionStream('brotli');
        } catch (e) {
          fail('当前浏览器不支持原生 DecompressionStream("brotli")，请使用 Firefox 137+ / Zen。');
          return;
        }
        function sendSW(worker, msg) {
          return new Promise(function (resolve, reject) {
            var ch = new MessageChannel();
            ch.port1.onmessage = function (e) { resolve(e.data); };
            worker.postMessage(msg, [ch.port2]);
            setTimeout(function () { reject(new Error('Service Worker 响应超时')); }, 15000);
          });
        }
        try {
          var reg = await navigator.serviceWorker.register('./sw.js', { scope: './' });
          await navigator.serviceWorker.ready;
          if (!navigator.serviceWorker.controller) {
            // 强制刷新（Ctrl/Cmd+Shift+R）会绕过 Service Worker，做一次普通导航接管
            await new Promise(function (resolve) {
              navigator.serviceWorker.addEventListener('controllerchange', resolve, { once: true });
              setTimeout(resolve, 1500);
            });
          }
          if (!navigator.serviceWorker.controller) {
            var KEY = 'ec_pak_reloaded';
            if (!sessionStorage.getItem(KEY)) {
              sessionStorage.setItem(KEY, '1');
              statusEl.textContent = '正在挂载 Service Worker…';
              location.replace(location.href);
              return;
            }
            sessionStorage.removeItem(KEY);
            fail('Service Worker 未能接管页面，请用普通刷新（不要强制刷新 Ctrl/Cmd+Shift+R）。');
            return;
          }
          sessionStorage.removeItem('ec_pak_reloaded');
          var worker = navigator.serviceWorker.controller;
          var params = new URLSearchParams(location.search);
          var customPak = params.get('pak');
          statusEl.textContent = '正在读取 ' + (customPak || '__PAK_NAME__') + ' 资源索引…';
          var res = await sendSW(worker, customPak ? { type: 'SET_PAK_URL', url: customPak } : { type: 'PING' });
          if (!res || !res.ok) {
            throw new Error((res && res.error) || '无法读取资源包索引');
          }
          statusEl.textContent = '索引就绪（' + res.count + ' 个条目），正在启动游戏…';
          var search = params.toString();
          location.replace('./game.html' + (search ? '?' + search : ''));
        } catch (err) {
          fail('启动失败：' + (err && err.message ? err.message : String(err)));
          console.error('[eaglercraft-xip]', err);
        }
      })();
    </script>
  </body>
</html>
"""


def find_brotli() -> str:
    for cand in (shutil.which("brotli"), "/usr/local/bin/brotli", "/opt/homebrew/bin/brotli", "/usr/bin/brotli"):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    raise RuntimeError("brotli CLI not found")


def brotli_compress_bytes(brotli_bin: str, data: bytes) -> bytes:
    res = subprocess.run([brotli_bin, "-q", "11", "-c"], input=data, capture_output=True)
    if res.returncode != 0:
        raise RuntimeError(f"brotli failed: {res.stderr.decode('utf-8', 'replace')}")
    return res.stdout


def collect_files(dist_dir: Path) -> dict[str, Path]:
    files: dict[str, Path] = {}
    for path in sorted(dist_dir.rglob("*")):
        if not path.is_file() or path.name in SKIP_FILENAMES:
            continue
        rel = path.relative_to(dist_dir).as_posix()
        # 页面壳让位给磁盘上的引导页，包内叫 game.html
        if rel == "index.html":
            rel = PAGE_ENTRY_NAME
        files[rel] = path
    if PAGE_ENTRY_NAME not in files:
        raise FileNotFoundError(f"{dist_dir} 里没有 index.html（页面壳）")
    return files


def pack_xip(dist_dir: Path, out_dir: Path, pak_name: str, brotli_bin: str) -> dict:
    source_files = collect_files(dist_dir)

    blob_list: list[bytes] = []
    blob_id_by_sha: dict[str, int] = {}
    entries_meta: list[tuple[str, str, int, int]] = []  # (rel, mime, method, blob_id)
    dedup_saved = 0

    def intern_blob(payload: bytes) -> int:
        nonlocal dedup_saved
        h = hashlib.sha256(payload).hexdigest()
        if h in blob_id_by_sha:
            dedup_saved += len(payload)
            return blob_id_by_sha[h]
        bid = len(blob_list)
        blob_list.append(payload)
        blob_id_by_sha[h] = bid
        return bid

    br_saved = 0
    br_count = 0
    for rel, path in sorted(source_files.items()):
        ext = Path(rel).suffix.lower()
        raw = path.read_bytes()
        method = METHOD_RAW
        payload = raw
        if ext in BROTLI_ELIGIBLE_EXTS and len(raw) >= BR_MIN_BYTES:
            br = brotli_compress_bytes(brotli_bin, raw)
            if len(br) < len(raw) * BR_MIN_RATIO:
                br_saved += len(raw) - len(br)
                br_count += 1
                method = METHOD_BROTLI
                payload = br
        entries_meta.append((rel, mime_for(rel), method, intern_blob(payload)))

    # index.html 的 TeaVM.wasmGC.load("classes.wasm") 兜底路径：同一个 brotli blob，标记 SW 解压
    for wasm_rel, plain_rel in (("classes.wasm.br", "classes.wasm"),):
        if wasm_rel in source_files and plain_rel not in source_files:
            src = next(e for e in entries_meta if e[0] == wasm_rel)
            entries_meta.append((plain_rel, "application/wasm", METHOD_BROTLI, src[3]))
            dedup_saved += len(blob_list[src[3]])  # 别名条目复用同一 blob，零字节成本

    blob_offsets: list[int] = [0] * len(blob_list)
    data_start = HEADER_SIZE
    index_br = b""
    for _ in range(6):
        cursor = data_start
        for bid, blob in enumerate(blob_list):
            blob_offsets[bid] = cursor
            cursor += len(blob)
        files_index = {
            rel: [blob_offsets[bid], len(blob_list[bid]), mime, method]
            for rel, mime, method, bid in sorted(entries_meta)
        }
        idx_json = json.dumps({"v": 2, "files": files_index}, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        index_br = brotli_compress_bytes(brotli_bin, idx_json)
        next_start = HEADER_SIZE + len(index_br)
        if next_start == data_start:
            break
        data_start = next_start
    else:
        data_start = HEADER_SIZE + len(index_br) + 64
        cursor = data_start
        for bid, blob in enumerate(blob_list):
            blob_offsets[bid] = cursor
            cursor += len(blob)
        files_index = {
            rel: [blob_offsets[bid], len(blob_list[bid]), mime, method]
            for rel, mime, method, bid in sorted(entries_meta)
        }
        idx_json = json.dumps({"v": 2, "files": files_index}, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        index_br = brotli_compress_bytes(brotli_bin, idx_json)
        assert HEADER_SIZE + len(index_br) <= data_start

    out_dir.mkdir(parents=True, exist_ok=True)
    pak_path = out_dir / pak_name
    header = struct.pack("<4sIII", MAGIC, len(index_br), len(entries_meta), 1)
    with pak_path.open("wb") as out:
        out.write(header)
        out.write(index_br)
        pad = data_start - (HEADER_SIZE + len(index_br))
        if pad > 0:
            out.write(b"\x00" * pad)
        for blob in blob_list:
            out.write(blob)

    pak_sha12 = hashlib.sha256(pak_path.read_bytes()).hexdigest()[:12]
    (out_dir / "sw.js").write_text(
        SW_JS_TEMPLATE.replace("__PAK_NAME_JSON__", json.dumps(pak_name)).replace("__PAK_VERSION_JSON__", json.dumps(pak_sha12)),
        encoding="utf-8",
    )
    (out_dir / "index.html").write_text(INDEX_HTML_TEMPLATE.replace("__PAK_NAME__", pak_name), encoding="utf-8")

    return {
        "pak_path": pak_path,
        "pak_bytes": pak_path.stat().st_size,
        "src_bytes": sum(p.stat().st_size for p in source_files.values()),
        "file_count": len(entries_meta),
        "unique_blobs": len(blob_list),
        "index_br_bytes": len(index_br),
        "br_count": br_count,
        "br_saved": br_saved,
        "dedup_saved": dedup_saved,
        "pak_sha12": pak_sha12,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Pack Eaglercraft build into QPK2 eaglercraft.xip + SW loader.")
    ap.add_argument("--dist", type=Path, default=DEFAULT_DIST)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--name", type=str, default=DEFAULT_NAME)
    args = ap.parse_args(argv)

    dist_dir = args.dist.resolve()
    if not dist_dir.is_dir():
        raise FileNotFoundError(f"构建目录不存在: {dist_dir}")
    info = pack_xip(dist_dir, args.out.resolve(), args.name, find_brotli())

    print("\n=== Eaglercraft QPK2 (.xip) Pack Summary ===")
    print(f"Archive      : {info['pak_path']} ({info['pak_bytes'] / 1024 / 1024:.2f} MB)")
    print(f"Loose source : {info['src_bytes'] / 1024 / 1024:.2f} MB")
    print(f"Size delta   : {(info['pak_bytes'] - info['src_bytes']) / 1024 / 1024:+.2f} MB "
          f"({info['pak_bytes'] / info['src_bytes'] * 100:.1f}% of loose)")
    print(f"Entries      : {info['file_count']} files -> {info['unique_blobs']} unique blobs (index.br {info['index_br_bytes'] / 1024:.1f} KB)")
    print(f"Brotli -q 11 : {info['br_count']} entries (saved {info['br_saved'] / 1024:.1f} KB)")
    print(f"Deduplicated : saved {info['dedup_saved'] / 1024:.1f} KB")
    print(f"PAK_VERSION  : {info['pak_sha12']} (baked into sw.js, busts browser cache on rebuild)")
    print(f"Loader       : {args.out.resolve() / 'index.html'} + sw.js")
    if info["pak_bytes"] > info["src_bytes"]:
        print("\n[pack_xip] 失败：单包比散文件还大，检查压缩策略。", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
