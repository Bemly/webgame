#!/usr/bin/env python3
"""Pack Almiocion (RPG Maker MZ) into a single Range-fetchable `almiocion.xip`
archive (format QPK2) + minimal `index.html` & `sw.js` Service Worker loader.

Compression & packaging (100% browser-native, zero WASM):
  1. Images from compress_cache/avif_s0/ + manifest.json:
     - standalone AVIF (method=0, strict min-size vs original PNG/JPG)
     - AVFP rectangular patch (method=3: clearRect + drawImage)
     - AVFD alpha-masked overlay (method=4: drawImage over base)
     - exact pixel-identical alias (shares base offset/length)
  2. Audio from compress_cache/audio/ (Ogg Vorbis -q:a 0 for BGM/BGS, original SE/ME).
  3. Brotli -q 11 compression (method=2) for JS, CSS, HTML, JSON, TTF/OTF, WASM, EFKEFC.
  4. Exact-content SHA-256 deduplication.
  5. Game index.html injects `rmmz-tools.js` (minimap, cheat panel, resolution switcher,
     mobile virtual pad, save export/import).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import struct
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path("/Users/bemly/Projects/webgame/RMMZ/almiocion")
STAGED = ROOT / "staged"
CACHE = ROOT / "compress_cache"
WEB = ROOT / "web"
DEFAULT_OUT = ROOT / "dist-pak"
DEFAULT_NAME = "almiocion.xip"

MAGIC = b"QPK2"
HEADER_SIZE = 16
METHOD_RAW = 0
METHOD_BROTLI = 2
METHOD_AVFP = 3
METHOD_AVFD = 4

MIME_MAP = {
    ".html": "text/html; charset=utf-8",
    ".js": "application/javascript; charset=utf-8",
    ".mjs": "application/javascript; charset=utf-8",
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
    ".ogg": "audio/ogg",
    ".m4a": "audio/mp4",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
    ".wasm": "application/wasm",
    ".efkefc": "application/octet-stream",
}

BROTLI_EXTS = {".js", ".mjs", ".css", ".html", ".json", ".svg", ".ttf", ".otf", ".wasm", ".efkefc", ".txt"}

SW_JS_TEMPLATE = r"""/* Almiocion RMMZ QPK2 (.xip) Range + Brotli + AVFP/AVFD Service Worker */
'use strict';

const DEFAULT_PAK = __PAK_NAME_JSON__;
const PAK_VERSION = __PAK_VERSION_JSON__;
const DELTA_CACHE_NAME = 'rmmz-almiocion-delta-' + PAK_VERSION;
const MAGIC = 'QPK2';
const METHOD_RAW = 0;
const METHOD_BROTLI = 2;
const METHOD_AVFP = 3;
const METHOD_AVFD = 4;

let pakUrl = new URL(DEFAULT_PAK + '?v=' + PAK_VERSION, self.registration.scope).href;
let indexPromise = null;
let indexMap = null;
let lowerMap = null;

const BASE_LRU_MAX = 20;
const baseBitmapCache = new Map();
const baseBitmapPending = new Map();
const deltaPending = new Map();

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

async function decompressBrotli(buf) {
  if (typeof DecompressionStream !== 'function') {
    throw new Error("Browser lacks DecompressionStream('brotli')");
  }
  const ds = new DecompressionStream('brotli');
  const stream = new Response(buf).body.pipeThrough(ds);
  return await new Response(stream).arrayBuffer();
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
      if (flags & 1) {
        idxBuf = await decompressBrotli(idxBuf);
      }
      const parsed = JSON.parse(new TextDecoder('utf-8').decode(idxBuf));
      indexMap = parsed.files || {};
      lowerMap = new Map();
      for (const k of Object.keys(indexMap)) {
        lowerMap.set(k.toLowerCase(), k);
      }
      return indexMap;
    })().catch((err) => {
      indexPromise = null;
      throw err;
    });
  }
  return indexPromise;
}

async function getBaseBitmap(files, basePath) {
  if (baseBitmapCache.has(basePath)) {
    const bmp = baseBitmapCache.get(basePath);
    baseBitmapCache.delete(basePath);
    baseBitmapCache.set(basePath, bmp);
    return bmp;
  }
  if (baseBitmapPending.has(basePath)) {
    return baseBitmapPending.get(basePath);
  }
  const p = (async () => {
    const entry = files[basePath];
    if (!entry) throw new Error(`Delta base missing: ${basePath}`);
    const [offset, length, mime] = entry;
    const buf = await fetchRange(pakUrl, offset, offset + length - 1);
    const bmp = await createImageBitmap(new Blob([buf], { type: mime || 'image/avif' }));
    if (baseBitmapCache.size >= BASE_LRU_MAX) {
      const oldestKey = baseBitmapCache.keys().next().value;
      baseBitmapCache.delete(oldestKey);
    }
    baseBitmapCache.set(basePath, bmp);
    return bmp;
  })().finally(() => {
    baseBitmapPending.delete(basePath);
  });
  baseBitmapPending.set(basePath, p);
  return p;
}

async function compositeDelta(files, rel, entry) {
  const cacheKey = new URL(encodeURI(rel), self.registration.scope).href;
  try {
    const cache = await caches.open(DELTA_CACHE_NAME);
    const hit = await cache.match(cacheKey);
    if (hit) return hit;
  } catch (_) {}

  if (deltaPending.has(rel)) {
    const res = await deltaPending.get(rel);
    return res.clone();
  }

  const work = (async () => {
    const [offset, length, _mime, method, basePath, x, y, w, h] = entry;
    const [baseBmp, patchBuf] = await Promise.all([
      getBaseBitmap(files, basePath),
      fetchRange(pakUrl, offset, offset + length - 1),
    ]);
    const patchBmp = await createImageBitmap(new Blob([patchBuf], { type: 'image/avif' }));
    try {
      const canvas = new OffscreenCanvas(baseBmp.width, baseBmp.height);
      const ctx = canvas.getContext('2d');
      ctx.drawImage(baseBmp, 0, 0);
      if (method === METHOD_AVFP) {
        ctx.clearRect(x, y, w, h);
      }
      ctx.drawImage(patchBmp, x, y, w, h);
      const blob = await canvas.convertToBlob({ type: 'image/webp', quality: 0.90 });
      const response = new Response(blob, {
        status: 200,
        headers: {
          'Content-Type': blob.type || 'image/webp',
          'Content-Length': String(blob.size),
          'Cache-Control': 'public, max-age=31536000, immutable',
        },
      });
      try {
        const cache = await caches.open(DELTA_CACHE_NAME);
        await cache.put(cacheKey, response.clone());
      } catch (_) {}
      return response;
    } finally {
      if (typeof patchBmp.close === 'function') {
        try { patchBmp.close(); } catch (_) {}
      }
    }
  })().finally(() => {
    deltaPending.delete(rel);
  });

  deltaPending.set(rel, work);
  const res = await work;
  return res.clone();
}

self.addEventListener('install', () => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      try {
        const names = await caches.keys();
        await Promise.all(
          names
            .filter((n) => n.startsWith('rmmz-almiocion-delta-') && n !== DELTA_CACHE_NAME)
            .map((n) => caches.delete(n))
        );
      } catch (_) {}
      await self.clients.claim();
    })()
  );
});

self.addEventListener('message', (event) => {
  const msg = event.data;
  if (!msg || typeof msg !== 'object') return;
  if (msg.type === 'PING' && event.ports && event.ports[0]) {
    ensureIndex()
      .then((map) => event.ports[0].postMessage({ ok: true, count: Object.keys(map).length }))
      .catch((err) => event.ports[0].postMessage({ ok: false, error: String(err) }));
  }
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  if (req.method !== 'GET' && req.method !== 'HEAD') return;

  const scopeUrl = new URL(self.registration.scope);
  const reqUrl = new URL(req.url);
  if (reqUrl.origin !== scopeUrl.origin) return;
  if (!reqUrl.pathname.startsWith(scopeUrl.pathname)) return;

  let rel = reqUrl.pathname.slice(scopeUrl.pathname.length);
  if (rel === '' || rel === '/') rel = 'index.html';
  try { rel = decodeURIComponent(rel); } catch (_) {}

  // Never intercept index.html, the .xip archive itself, or sw.js
  if (rel === '' || rel === 'index.html' || rel === DEFAULT_PAK || rel === 'sw.js') return;

  event.respondWith(
    (async () => {
      const files = await ensureIndex();
      let key = rel;
      let entry = files[key];
      if (!entry && lowerMap) {
        const mapped = lowerMap.get(key.toLowerCase());
        if (mapped) {
          key = mapped;
          entry = files[key];
        }
      }
      if (!entry) {
        return fetch(req);
      }

      const [offset, length, mime, method] = entry;
      if (method === METHOD_AVFP || method === METHOD_AVFD) {
        return compositeDelta(files, key, entry);
      }

      let buf = await fetchRange(pakUrl, offset, offset + length - 1);
      if (method === METHOD_BROTLI) {
        buf = await decompressBrotli(buf);
      }

      const headers = {
        'Content-Type': mime || 'application/octet-stream',
        'Content-Length': String(buf.byteLength),
        'Cache-Control': key === 'index.html' ? 'no-cache' : 'public, max-age=31536000, immutable',
      };
      return new Response(req.method === 'HEAD' ? null : buf, { status: 200, headers });
    })()
  );
});
"""

BOOTSTRAP_HTML_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="apple-mobile-web-app-capable" content="yes">
<meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
<meta name="viewport" content="width=device-width,initial-scale=1,user-scalable=no">
<link rel="icon" id="rmmz-favicon" href="data:,">
<title>阿尔米奥锡安的医术师</title>
<style id="rmmz-boot-style">
  #rmmz-pak-loader {
    position: fixed; inset: 0; display: flex; flex-direction: column;
    align-items: center; justify-content: center; gap: 10px;
    background: #0b0b0d; color: #ddd;
    font: 15px/1.6 -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "PingFang SC", sans-serif;
    z-index: 999999;
  }
  #rmmz-pak-loader h1 { margin: 0; font-size: 20px; font-weight: 600; color: #eee; }
  #rmmz-pak-loader .sub { margin: 0; color: #9a9aa2; font-size: 13px; max-width: 520px; text-align: center; }
  #rmmz-pak-loader code { color: #c8b273; font-size: 12px; }
  #rmmz-pak-loader .err { color: #ff8a8a; }
</style>
</head>
<body style="background-color: black">
<div id="rmmz-pak-loader">
  <h1>阿尔米奥锡安的医术师</h1>
  <p class="sub" id="msg">正在初始化 Service Worker 与 __PAK_NAME__ 索引…</p>
  <p class="sub"><code>__PAK_NAME__</code> · AVIF/AVFD + Brotli-11</p>
</div>
<script>
(async function () {
  var msg = document.getElementById('msg');
  var loader = document.getElementById('rmmz-pak-loader');
  function showErr(t) { msg.textContent = t; msg.className = 'sub err'; }
  if (!('serviceWorker' in navigator)) {
    return showErr('此浏览器不支持 Service Worker（请通过 http://localhost 或 https:// 访问）。');
  }
  try { new DecompressionStream('brotli'); } catch (_) {
    return showErr('当前浏览器不支持原生 DecompressionStream("brotli")（请使用 Firefox / Zen 等支持 Brotli 流的浏览器）。');
  }
  function sendSW(worker, data) {
    return new Promise(function (resolve, reject) {
      var ch = new MessageChannel();
      ch.port1.onmessage = function (e) { resolve(e.data); };
      worker.postMessage(data, [ch.port2]);
      setTimeout(function () { reject(new Error('Service Worker 响应超时')); }, 15000);
    });
  }
  function loadCss(href) {
    return new Promise(function (resolve, reject) {
      var l = document.createElement('link');
      l.rel = 'stylesheet'; l.href = href;
      l.onload = resolve;
      l.onerror = function () { reject(new Error('加载样式失败: ' + href)); };
      document.head.appendChild(l);
    });
  }
  function loadScript(src) {
    return new Promise(function (resolve, reject) {
      var s = document.createElement('script');
      s.type = 'text/javascript'; s.src = src; s.async = false;
      s.onload = resolve;
      s.onerror = function () { reject(new Error('加载脚本失败: ' + src)); };
      document.body.appendChild(s);
    });
  }
  try {
    await navigator.serviceWorker.register('./sw.js', { scope: './' });
    await navigator.serviceWorker.ready;
    if (!navigator.serviceWorker.controller) {
      await new Promise(function (resolve) {
        navigator.serviceWorker.addEventListener('controllerchange', resolve, { once: true });
        setTimeout(resolve, 1500);
      });
    }
    if (!navigator.serviceWorker.controller) {
      var key = 'xip_boot_almiocion_once';
      if (!sessionStorage.getItem(key)) {
        sessionStorage.setItem(key, '1');
        msg.textContent = '正在重新挂载 Service Worker…';
        location.replace(location.href);
        return;
      }
      sessionStorage.removeItem(key);
      return showErr('Service Worker 未接管页面（请使用普通刷新而非强制刷新 Cmd/Ctrl+Shift+R）。');
    }
    sessionStorage.removeItem('xip_boot_almiocion_once');
    msg.textContent = '正在读取 __PAK_NAME__ 索引…';
    var res = await sendSW(navigator.serviceWorker.controller, { type: 'PING' });
    if (!res || !res.ok) {
      return showErr('读取资源包索引失败: ' + ((res && res.error) || '未知错误'));
    }
    var fav = document.getElementById('rmmz-favicon');
    if (fav) { fav.type = 'image/png'; fav.href = 'icon/icon.png'; }
    msg.textContent = '索引就绪（' + res.count + ' 个资源），正在启动游戏…';
    await loadCss('css/game.css');
    await loadScript('js/main.js');
    await loadScript('rmmz-tools.js');
    if (loader && loader.parentNode) loader.parentNode.removeChild(loader);
    var st = document.getElementById('rmmz-boot-style');
    if (st && st.parentNode) st.parentNode.removeChild(st);
  } catch (err) {
    showErr('启动失败: ' + (err && err.message ? err.message : String(err)));
    console.error('[almiocion-xip]', err);
  }
})();
</script>
</body>
</html>
"""


def brotli_compress(data: bytes) -> bytes:
    r = subprocess.run(["brotli", "-q", "11", "-c"], input=data, capture_output=True, check=True)
    return r.stdout


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--speed", type=int, default=0)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--name", default=DEFAULT_NAME)
    args = ap.parse_args()

    t0 = time.time()
    avif_dir = CACHE / f"avif_s{args.speed}"
    audio_opus_cache = CACHE / "audio_opus"
    audio_cache = CACHE / "audio"
    fonts_cache = CACHE / "fonts"
    manifest = json.loads((CACHE / "manifest.json").read_text("utf-8"))

    # Collect all staged files + web/rmmz-tools.js
    items: list[tuple[str, bytes, str, int, list | None]] = []
    # (rel, payload_bytes, mime, method, extra_delta_meta)

    raw_bytes_total = 0
    stats = {"avif": 0, "avfp": 0, "avfd": 0, "alias": 0, "brotli": 0, "audio": 0, "raw": 0}
    aliases: list[tuple[str, str]] = []  # (rel, base_rel)

    # First gather brotli tasks to run in parallel
    brotli_jobs: list[tuple[str, bytes, str]] = []

    for p in sorted(STAGED.rglob("*")):
        if not p.is_file() or p.name in (".DS_Store", "Thumbs.db"):
            continue
        rel = p.relative_to(STAGED).as_posix()
        ext = p.suffix.lower()
        orig = p.read_bytes()
        raw_bytes_total += len(orig)

        # Skip index.html inside .xip (served directly from dist-pak/index.html)
        if rel == "index.html":
            continue

        # Patch js/main.js so async boot after document.readyState==='complete' still triggers onWindowLoad
        if rel == "js/main.js":
            mjs = orig.decode("utf-8", errors="replace")
            old_block = """    onScriptLoad() {
        if (++this.loadCount === this.numScripts) {
            PluginManager.setup($plugins);
        }
    }"""
            new_block = """    onScriptLoad() {
        if (++this.loadCount === this.numScripts) {
            PluginManager.setup($plugins);
            if (document.readyState === "complete") {
                const scripts = Array.from(document.querySelectorAll("script[src^='js/plugins/']"));
                let pending = scripts.length;
                const finish = () => {
                    if (--pending <= 0) {
                        const waitXhr = () => {
                            if (this.xhrSucceeded) this.onWindowLoad();
                            else setTimeout(waitXhr, 20);
                        };
                        waitXhr();
                    }
                };
                if (pending === 0) {
                    this.onWindowLoad();
                } else {
                    for (const sc of scripts) {
                        sc.addEventListener("load", finish, { once: true });
                        sc.addEventListener("error", finish, { once: true });
                    }
                }
            }
        }
    }"""
            assert old_block in mjs, "js/main.js onScriptLoad pattern not found!"
            mjs = mjs.replace(old_block, new_block, 1)
            orig = mjs.encode("utf-8")
            brotli_jobs.append((rel, orig, MIME_MAP[".js"]))
            continue

        # Image with AVIF / AVFP / AVFD / alias
        if rel in manifest:
            mi = manifest[rel]
            kind = mi["kind"]
            if kind == "alias":
                aliases.append((rel, mi["base"]))
                stats["alias"] += 1
                continue
            cand = avif_dir / f"{mi['task_id']}.avif"
            if cand.is_file() and cand.stat().st_size > 0:
                cb = cand.read_bytes()
                if len(cb) < len(orig):
                    if kind == "avfp":
                        items.append((rel, cb, "image/avif", METHOD_AVFP, [mi["base"]] + mi["rect"]))
                        stats["avfp"] += 1
                    elif kind == "avfd":
                        items.append((rel, cb, "image/avif", METHOD_AVFD, [mi["base"]] + mi["rect"]))
                        stats["avfd"] += 1
                    else:
                        items.append((rel, cb, "image/avif", METHOD_RAW, None))
                        stats["avif"] += 1
                    continue
            # Fallback to original if AVIF wasn't smaller
            items.append((rel, orig, MIME_MAP.get(ext, "application/octet-stream"), METHOD_RAW, None))
            stats["raw"] += 1
            continue

        # Patch js/rmmz_core.js so Ogg Opus (OpusHead/OpusTags) also parses LOOPSTART/LOOPLENGTH
        if rel == "js/rmmz_core.js":
            core_js = orig.decode("utf-8", errors="replace")
            old_vorb = """            if (this._readFourCharacters(view, index + 1) === "vorb") {
                const headerType = view.getUint8(index);
                if (headerType === 1) {
                    this._sampleRate = view.getUint32(index + 12, true);
                } else if (headerType === 3) {
                    this._readMetaData(view, index, size);
                }
                vorbisHeaderFound = true;
            }"""
            new_vorb = """            if (this._readFourCharacters(view, index + 1) === "vorb") {
                const headerType = view.getUint8(index);
                if (headerType === 1) {
                    this._sampleRate = view.getUint32(index + 12, true);
                } else if (headerType === 3) {
                    this._readMetaData(view, index, size);
                }
                vorbisHeaderFound = true;
            } else if (this._readFourCharacters(view, index) === "Opus") {
                const tag = this._readFourCharacters(view, index + 4);
                if (tag === "Head") {
                    this._sampleRate = 48000;
                } else if (tag === "Tags") {
                    this._readMetaData(view, index, size);
                }
                vorbisHeaderFound = true;
            }"""
            if old_vorb in core_js:
                core_js = core_js.replace(old_vorb, new_vorb, 1)
                orig = core_js.encode("utf-8")
            brotli_jobs.append((rel, orig, MIME_MAP[".js"]))
            continue

        # Subsetted fonts (still Brotli-11 compressed)
        if rel.startswith("fonts/"):
            fc = fonts_cache / p.name
            if fc.is_file() and fc.stat().st_size < len(orig):
                orig = fc.read_bytes()
            if ext in BROTLI_EXTS and len(orig) >= 128:
                brotli_jobs.append((rel, orig, MIME_MAP.get(ext, "application/octet-stream")))
            else:
                items.append((rel, orig, MIME_MAP.get(ext, "application/octet-stream"), METHOD_RAW, None))
                stats["raw"] += 1
            continue

        # Compressed audio (prefer Ogg Opus, fallback to Vorbis cache)
        if rel.startswith("audio/"):
            sub_rel = rel[len("audio/"):]
            ac_opus = audio_opus_cache / sub_rel
            ac_vorb = audio_cache / sub_rel
            chosen = None
            if ac_opus.is_file() and ac_opus.stat().st_size < len(orig):
                chosen = ac_opus
            elif ac_vorb.is_file() and ac_vorb.stat().st_size < len(orig):
                chosen = ac_vorb
            if chosen is not None:
                items.append((rel, chosen.read_bytes(), "audio/ogg", METHOD_RAW, None))
                stats["audio"] += 1
                continue

        # Brotli eligible files
        if ext in BROTLI_EXTS and len(orig) >= 128:
            brotli_jobs.append((rel, orig, MIME_MAP.get(ext, "application/octet-stream")))
            continue

        items.append((rel, orig, MIME_MAP.get(ext, "application/octet-stream"), METHOD_RAW, None))
        stats["raw"] += 1

    # Add web/rmmz-tools.js
    tools_js = (WEB / "rmmz-tools.js").read_bytes()
    brotli_jobs.append(("rmmz-tools.js", tools_js, MIME_MAP[".js"]))

    print(f"[pack] Brotli-11 compressing {len(brotli_jobs)} text/font/data/wasm files...", flush=True)

    def do_br(job):
        rel, orig, mime = job
        comp = brotli_compress(orig)
        if len(comp) < len(orig):
            return (rel, comp, mime, METHOD_BROTLI, None)
        return (rel, orig, mime, METHOD_RAW, None)

    with ThreadPoolExecutor(max_workers=10) as ex:
        for res in ex.map(do_br, brotli_jobs):
            items.append(res)
            stats["brotli" if res[3] == METHOD_BROTLI else "raw"] += 1

    # Deduplicate payloads by SHA-256
    blob_chunks: list[bytes] = []
    sha_to_span: dict[str, tuple[int, int]] = {}
    rel_offset = 0
    index_files: dict[str, list] = {}
    dedup_saved = 0

    for rel, payload, mime, method, extra in sorted(items, key=lambda x: x[0]):
        h = hashlib.sha256(payload).hexdigest()
        if h in sha_to_span:
            off, ln = sha_to_span[h]
            dedup_saved += ln
        else:
            off, ln = rel_offset, len(payload)
            sha_to_span[h] = (off, ln)
            blob_chunks.append(payload)
            rel_offset += ln
        if extra is not None:
            index_files[rel] = [off, ln, mime, method] + extra
        else:
            index_files[rel] = [off, ln, mime, method]

    # Resolve aliases
    for rel, base_rel in aliases:
        if base_rel in index_files:
            index_files[rel] = list(index_files[base_rel])

    # Exact offset encoding with zero oscillation:
    # Reserve fixed space for compressed index, pad gap with NUL bytes, write exact idx_len in header.
    def encode_index(base_offset: int) -> bytes:
        shifted = {}
        for k, v in index_files.items():
            nv = list(v)
            nv[0] = v[0] + base_offset
            shifted[k] = nv
        raw_json = json.dumps({"v": 2, "files": shifted}, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        return brotli_compress(raw_json)

    probe_idx = encode_index(HEADER_SIZE + 65536)
    allocated_idx = len(probe_idx) + 1024
    data_start = HEADER_SIZE + allocated_idx
    idx_bytes = encode_index(data_start)
    assert len(idx_bytes) <= allocated_idx, f"Index overflow: {len(idx_bytes)} > {allocated_idx}"
    idx_pad = b"\x00" * (allocated_idx - len(idx_bytes))

    args.out.mkdir(parents=True, exist_ok=True)
    pak_path = args.out / args.name
    header = MAGIC + struct.pack("<III", len(idx_bytes), len(index_files), 1)
    with open(pak_path, "wb") as f:
        f.write(header)
        f.write(idx_bytes)
        f.write(idx_pad)
        for ch in blob_chunks:
            f.write(ch)

    # Self-verify binary integrity before finishing
    with open(pak_path, "rb") as vf:
        vhdr = vf.read(16)
        assert vhdr[:4] == MAGIC
        v_ilen, v_cnt, v_flg = struct.unpack("<III", vhdr[4:16])
        v_idx = json.loads(subprocess.run(["brotli", "-dc"], input=vf.read(v_ilen), capture_output=True, check=True).stdout)["files"]
        assert len(v_idx) == len(index_files)
        for check_key in ("js/main.js", "rmmz-tools.js", "data/System.json"):
            ent = v_idx[check_key]
            vf.seek(ent[0])
            raw_b = vf.read(ent[1])
            if ent[3] == METHOD_BROTLI:
                raw_b = subprocess.run(["brotli", "-dc"], input=raw_b, capture_output=True, check=True).stdout
            assert len(raw_b) > 50, f"Self-verify failed for {check_key}"
    print("[pack] Binary self-verification PASSED (header, Brotli index, js/main.js, rmmz-tools.js, System.json)!", flush=True)

    pak_sz = pak_path.stat().st_size
    pak_ver = hashlib.sha256(pak_path.read_bytes()).hexdigest()[:12]

    sw_js = (
        SW_JS_TEMPLATE
        .replace("__PAK_NAME_JSON__", json.dumps(args.name))
        .replace("__PAK_VERSION_JSON__", json.dumps(pak_ver))
    )
    (args.out / "sw.js").write_text(sw_js, "utf-8")

    boot_html = BOOTSTRAP_HTML_TEMPLATE.replace("__PAK_NAME__", args.name)
    (args.out / "index.html").write_text(boot_html, "utf-8")

    print(f"\n=== PACK COMPLETE ({time.time()-t0:.1f}s) ===")
    print(f"  Output   : {pak_path} ({pak_sz/1048576:.2f} MiB, version={pak_ver})")
    print(f"  Staged   : {raw_bytes_total/1048576:.2f} MiB -> {pak_sz/1048576:.2f} MiB (-{(1-pak_sz/raw_bytes_total)*100:.1f}%)")
    print(f"  Entries  : {len(index_files)} | Index: {len(idx_bytes)/1024:.1f} KiB (Brotli-11) | Dedup saved: {dedup_saved/1048576:.2f} MiB")
    print(f"  Breakdown: {stats}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
