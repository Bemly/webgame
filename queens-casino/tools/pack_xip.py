#!/usr/bin/env python3
"""Pack Queens Casino into a single ultra-compact Range-fetchable `queen.xip`
archive (format QPK2) + minimal `index.html` & `sw.js` Service Worker loader.

Compression pipeline (100% browser-native, zero WASM):
  1. Multi-base AVFP rectangular-patch diffing (aligned with softpal's avfp_convert.py)
     for all character sprite & CG series directly from lossless raw PNGs:
     - Exact pixel-identical frames -> 0-byte alias to base
     - Small-area diff frames (<= 45% area) -> tiny (x,y,w,h) AVIF patch (method=3)
     - Standalone/base frames -> full AVIF at --avif-quality / --avif-alpha-quality
  2. Brotli -q 11 compression (method=2) for JS, CSS, fonts, and compressible files,
     decoded natively in sw.js via `DecompressionStream('brotli')`.
  3. Brotli -q 11 compressed QPK2 JSON index.
  4. Exact-content SHA-256 deduplication (identical payloads share one byte range).

Binary layout of `queen.xip` (format QPK2):
  Bytes 0..4   : b"QPK2"
  Bytes 4..8   : uint32 LE — byte length of Brotli-11 compressed UTF-8 JSON index
  Bytes 8..12  : uint32 LE — entry count
  Bytes 12..16 : uint32 LE — flags (bit 0 = 1 => Brotli index)
  Bytes 16..16+idx_len : Brotli-11 JSON:
      {"v": 2, "files": {
         "rel/path": [offset, length, mime, method]                     # method 0=raw, 2=brotli
         "rel/path": [offset, length, "image/avif", 3, basePath, x,y,w,h] # method 3=AVFP patch
      }}
  Bytes 16+idx_len..EOF : deduplicated raw/compressed payloads

Usage:
    python3 tools/pack_xip.py [--dist dist] [--raw raw/app_unpacked/out/renderer]
                              [--out dist-pak] [--name queen.xip]
                              [--avif-quality 45] [--avif-alpha-quality 70] [--avif-speed 4]
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import io
import json
import os
import re
import shutil
import struct
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_DIST = ROOT_DIR / "dist"
DEFAULT_RAW = ROOT_DIR / "raw" / "app_unpacked" / "out" / "renderer"
DEFAULT_CACHE = ROOT_DIR / "raw" / "compress_cache"
DEFAULT_OUT = ROOT_DIR / "dist-pak"
DEFAULT_NAME = "queen.xip"

MAGIC = b"QPK2"
HEADER_SIZE = 16
METHOD_RAW = 0
METHOD_BROTLI = 2
METHOD_AVFP = 3

SKIP_FILENAMES = {".DS_Store", "desktop.ini", "Thumbs.db"}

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
    ".m4a": "audio/mp4",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".otf": "font/otf",
    ".ttf": "font/ttf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}

BROTLI_ELIGIBLE_EXTS = {".js", ".mjs", ".css", ".html", ".json", ".svg", ".otf", ".ttf", ".wav", ".txt"}

SW_JS_TEMPLATE = r"""/* Queens Casino QPK2 (.xip) Range + Brotli + AVFP Service Worker */
'use strict';

const DEFAULT_PAK = __PAK_NAME_JSON__;
const PAK_VERSION = __PAK_VERSION_JSON__;
const AVFP_CACHE_NAME = 'qc-avfp-' + PAK_VERSION;
const MAGIC = 'QPK2';
const METHOD_RAW = 0;
const METHOD_BROTLI = 2;
const METHOD_AVFP = 3;

let pakUrl = new URL(DEFAULT_PAK + '?v=' + PAK_VERSION, self.registration.scope).href;
let indexPromise = null;
let indexMap = null;

// Small LRU cache of decoded AVFP base ImageBitmaps (so 41 expressions share 1 decoded base)
const BASE_LRU_MAX = 16;
const baseBitmapCache = new Map();
const baseBitmapPending = new Map();
// Deduplicate concurrent AVFP composites for the same rel path
const avfpPending = new Map();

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

async function gunzipOrBrotli(buf, algo) {
  if (typeof DecompressionStream !== 'function') {
    throw new Error(`Browser lacks DecompressionStream('${algo}')`);
  }
  const ds = new DecompressionStream(algo);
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
      if (magic !== MAGIC) {
        throw new Error(`Invalid archive magic: ${magic}`);
      }
      const view = new DataView(hdrBuf);
      const indexLen = readUint32LE(view, 4);
      const flags = readUint32LE(view, 12);
      let idxBuf = await fetchRange(pakUrl, 16, 16 + indexLen - 1);
      if (flags & 1) {
        idxBuf = await gunzipOrBrotli(idxBuf, 'brotli');
      }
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
    if (!entry) {
      throw new Error(`AVFP base missing: ${basePath}`);
    }
    const [offset, length, mime] = entry;
    const buf = await fetchRange(pakUrl, offset, offset + length - 1);
    const bmp = await createImageBitmap(new Blob([buf], { type: mime || 'image/avif' }));
    if (baseBitmapCache.size >= BASE_LRU_MAX) {
      const oldestKey = baseBitmapCache.keys().next().value;
      // Do not call .close() here: concurrent compositeAvfp() calls may still hold a reference; let GC reclaim it.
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

async function compositeAvfp(files, rel, entry) {
  const cacheKey = new URL(rel, self.registration.scope).href;
  try {
    const cache = await caches.open(AVFP_CACHE_NAME);
    const hit = await cache.match(cacheKey);
    if (hit) {
      return hit;
    }
  } catch (_) {}

  if (avfpPending.has(rel)) {
    const res = await avfpPending.get(rel);
    return res.clone();
  }

  const work = (async () => {
    const [offset, length, _mime, _method, basePath, x, y, w, h] = entry;
    const [baseBmp, patchBuf] = await Promise.all([
      getBaseBitmap(files, basePath),
      fetchRange(pakUrl, offset, offset + length - 1),
    ]);
    const patchBmp = await createImageBitmap(new Blob([patchBuf], { type: 'image/avif' }));
    try {
      const canvas = new OffscreenCanvas(baseBmp.width, baseBmp.height);
      const ctx = canvas.getContext('2d');
      ctx.drawImage(baseBmp, 0, 0);
      ctx.clearRect(x, y, w, h);
      ctx.drawImage(patchBmp, x, y, w, h);
      const blob = await canvas.convertToBlob({ type: 'image/webp', quality: 0.88 });
      const response = new Response(blob, {
        status: 200,
        headers: {
          'Content-Type': blob.type || 'image/webp',
          'Content-Length': String(blob.size),
          'Cache-Control': 'public, max-age=31536000, immutable',
        },
      });
      try {
        const cache = await caches.open(AVFP_CACHE_NAME);
        await cache.put(cacheKey, response.clone());
      } catch (_) {}
      return response;
    } finally {
      if (typeof patchBmp.close === 'function') {
        try { patchBmp.close(); } catch (_) {}
      }
    }
  })().finally(() => {
    avfpPending.delete(rel);
  });

  avfpPending.set(rel, work);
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
            .filter((n) => n.startsWith('qc-avfp-') && n !== AVFP_CACHE_NAME)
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
  if (msg.type === 'SET_PAK_URL' && typeof msg.url === 'string' && msg.url) {
    const resolved = new URL(msg.url, self.registration.scope).href;
    if (resolved !== pakUrl) {
      pakUrl = resolved;
      indexMap = null;
      indexPromise = null;
      baseBitmapCache.clear();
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
      const method = entry[3] || METHOD_RAW;
      if (method === METHOD_AVFP) {
        if (req.method === 'HEAD') {
          return new Response(null, { status: 200, headers: { 'Content-Type': 'image/webp' } });
        }
        return await compositeAvfp(files, rel, entry);
      }
      const [offset, length, mime] = entry;
      let body = null;
      if (req.method !== 'HEAD') {
        const rawBuf = await fetchRange(pakUrl, offset, offset + length - 1);
        body = method === METHOD_BROTLI ? await gunzipOrBrotli(rawBuf, 'brotli') : rawBuf;
      }
      const isImmutable = /^(assets|images|scenes|sounds|fonts)\//.test(rel);
      const headers = {
        'Content-Type': mime || 'application/octet-stream',
        'Cache-Control': isImmutable ? 'public, max-age=31536000, immutable' : 'no-cache',
      };
      if (body) {
        headers['Content-Length'] = String(body.byteLength);
      }
      return new Response(body, { status: 200, headers });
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
    <link rel="icon" id="qc-pak-favicon" href="data:," />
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
        try {
          new DecompressionStream('brotli');
        } catch (_) {
          showError('当前浏览器不支持原生 DecompressionStream("brotli")（建议使用 Firefox / Zen 等支持 Brotli 流的浏览器）。');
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
              setTimeout(resolve, 1500);
            });
          }
          if (!navigator.serviceWorker.controller) {
            // Hard refresh (Ctrl/Cmd+Shift+R) bypasses Service Worker; do one normal navigation
            const key = 'qc_sw_reloaded';
            if (!sessionStorage.getItem(key)) {
              sessionStorage.setItem(key, '1');
              statusEl.textContent = '正在重新挂载 Service Worker…';
              location.replace(location.href);
              return;
            }
            sessionStorage.removeItem(key);
            throw new Error('Service Worker 未能接管当前页面（请使用普通刷新而非强制刷新 Ctrl/Cmd+Shift+R）');
          }
          sessionStorage.removeItem('qc_sw_reloaded');
          const worker = navigator.serviceWorker.controller;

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

          const fav = document.getElementById('qc-pak-favicon');
          if (fav) { fav.type = 'image/png'; fav.href = './favicon.png'; }
          statusEl.textContent = '索引就绪（' + res.count + ' 个资源），正在启动游戏…';
          await Promise.all([loadCss('./web/shell.css'), loadCss('__CSS_PATH__')]);
          if (__HAS_PINNED__) {
            await loadScript('./web/pinned_save.js', false);
          }
          await loadScript('./web/shim.js', false);
          await loadScript('__JS_PATH__', true);
          if (document.readyState !== 'loading') {
            const winEl = document.getElementById('window');
            if (winEl && winEl.childElementCount === 0) {
              document.dispatchEvent(new Event('DOMContentLoaded', { bubbles: true }));
            }
          }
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


def _encode_avif_pil(im, quality: int, alpha_quality: int, speed: int) -> bytes:
    has_alpha = im.mode in ("RGBA", "LA") or ("transparency" in im.info)
    if has_alpha:
        rgba = im.convert("RGBA")
        has_alpha = rgba.getchannel("A").getextrema()[0] < 255
        im = rgba if has_alpha else rgba.convert("RGB")
    else:
        im = im.convert("RGB")
    buf = io.BytesIO()
    if has_alpha:
        im.save(buf, "AVIF", quality=quality, alpha_quality=alpha_quality, speed=speed)
    else:
        im.save(buf, "AVIF", quality=quality, speed=speed)
    return buf.getvalue()


def _process_series_group(args: tuple) -> list[dict]:
    """Worker process: compute multi-base AVFP patches for one image series group."""
    import numpy as np
    from PIL import Image

    sub, grp, items, cache_dir_str, quality, alpha_quality, speed, max_patch_ratio = args
    cache_dir = Path(cache_dir_str)
    avif_cache = cache_dir / "avif"
    avfp_cache = cache_dir / "avfp"
    avif_cache.mkdir(parents=True, exist_ok=True)
    avfp_cache.mkdir(parents=True, exist_ok=True)

    def encode_full_cached(png_path: Path) -> bytes:
        raw = png_path.read_bytes()
        h = hashlib.sha256(raw).hexdigest()[:16]
        cp = avif_cache / f"{h}_q{quality}_aq{alpha_quality}_s{speed}.avif"
        if cp.is_file() and cp.stat().st_size > 0:
            return cp.read_bytes()
        im = Image.open(png_path)
        im.load()
        out = _encode_avif_pil(im, quality, alpha_quality, speed)
        tmp = cp.with_suffix(f".tmp.{os.getpid()}.avif")
        tmp.write_bytes(out)
        tmp.replace(cp)
        return out

    def encode_patch_cached(base_h: str, cur_h: str, crop_im, rect: tuple[int, int, int, int]) -> bytes:
        x, y, w, h = rect
        cp = avfp_cache / f"{base_h}_{cur_h}_{x}_{y}_{w}_{h}_q{quality}_aq{alpha_quality}_s{speed}.avif"
        if cp.is_file() and cp.stat().st_size > 0:
            return cp.read_bytes()
        out = _encode_avif_pil(crop_im, quality, alpha_quality, speed)
        tmp = cp.with_suffix(f".tmp.{os.getpid()}.avif")
        tmp.write_bytes(out)
        tmp.replace(cp)
        return out

    bases: list[tuple[str, str, np.ndarray]] = []  # (rel_avif, sha16, rgba_arr)
    results: list[dict] = []

    for _frame_idx, png_str, rel_avif in items:
        png_path = Path(png_str)
        cur_raw = png_path.read_bytes()
        cur_h = hashlib.sha256(cur_raw).hexdigest()[:16]
        im = Image.open(png_path)
        im.load()
        arr = np.array(im.convert("RGBA"))

        best_base = None
        best_ratio = 1.0
        best_rect = None
        for b_rel, b_h, b_arr in bases:
            if b_arr.shape != arr.shape:
                continue
            ys, xs = np.where(np.any(arr != b_arr, axis=2))
            if len(ys) == 0:
                best_base = (b_rel, b_h)
                best_ratio = 0.0
                best_rect = (0, 0, 0, 0)
                break
            y0, y1 = int(ys.min()), int(ys.max()) + 1
            x0, x1 = int(xs.min()), int(xs.max()) + 1
            ratio = ((y1 - y0) * (x1 - x0)) / (arr.shape[0] * arr.shape[1])
            if ratio < best_ratio:
                best_ratio = ratio
                best_base = (b_rel, b_h)
                best_rect = (x0, y0, x1 - x0, y1 - y0)

        if best_base is not None and best_ratio == 0.0:
            results.append({"rel": rel_avif, "kind": "alias", "base": best_base[0]})
            continue

        if best_base is not None and best_ratio <= max_patch_ratio and best_rect is not None:
            x, y, w, h = best_rect
            crop = Image.fromarray(arr[y : y + h, x : x + w], "RGBA")
            patch_bytes = encode_patch_cached(best_base[1], cur_h, crop, best_rect)
            results.append({
                "rel": rel_avif,
                "kind": "avfp",
                "base": best_base[0],
                "rect": best_rect,
                "data": patch_bytes,
            })
            continue

        # Become a new base frame
        full_bytes = encode_full_cached(png_path)
        bases.append((rel_avif, cur_h, arr))
        results.append({"rel": rel_avif, "kind": "full", "data": full_bytes})

    return results


def _encode_standalone_avif(args: tuple[str, str, str, int, int, int]) -> tuple[str, bytes]:
    from PIL import Image

    rel_avif, png_str, avif_cache_str, quality, alpha_quality, speed = args
    png_path = Path(png_str)
    raw = png_path.read_bytes()
    h = hashlib.sha256(raw).hexdigest()[:16]
    cp = Path(avif_cache_str) / f"{h}_q{quality}_aq{alpha_quality}_s{speed}.avif"
    if cp.is_file() and cp.stat().st_size > 0:
        return rel_avif, cp.read_bytes()
    im = Image.open(png_path)
    im.load()
    out = _encode_avif_pil(im, quality, alpha_quality, speed)
    tmp = cp.with_suffix(f".tmp.{os.getpid()}.avif")
    tmp.write_bytes(out)
    tmp.replace(cp)
    return rel_avif, out


def pack_xip(
    dist_dir: Path,
    raw_dir: Path | None,
    cache_dir: Path,
    out_dir: Path,
    pak_name: str,
    avif_quality: int,
    avif_alpha_quality: int,
    avif_speed: int,
    max_patch_ratio: float,
    jobs: int,
) -> dict:
    if not dist_dir.is_dir() or not (dist_dir / "index.html").is_file():
        raise FileNotFoundError(f"Invalid dist directory (missing index.html): {dist_dir}")

    brotli_bin = find_brotli()
    js_files = sorted((dist_dir / "assets").glob("index-*.js"))
    css_files = sorted((dist_dir / "assets").glob("index-*.css"))
    if len(js_files) != 1 or len(css_files) != 1:
        raise RuntimeError(f"Expected 1 index-*.js and 1 index-*.css in {dist_dir / 'assets'}")

    js_rel = "./" + js_files[0].relative_to(dist_dir).as_posix()
    css_rel = "./" + css_files[0].relative_to(dist_dir).as_posix()
    has_pinned = (dist_dir / "web" / "pinned_save.js").is_file()

    # Collect all active files from dist/ (skip .br, index.html, junk)
    dist_files: dict[str, Path] = {}
    for root, dirs, files in os.walk(dist_dir):
        dirs.sort()
        for fn in sorted(files):
            if fn in SKIP_FILENAMES or fn.endswith(".br"):
                continue
            p = Path(root) / fn
            rel = p.relative_to(dist_dir).as_posix()
            if rel == "index.html":
                continue
            dist_files[rel] = p

    # Build AVFP + re-encoded AVIF map from lossless raw PNGs if raw_dir exists
    image_overrides: dict[str, dict] = {}
    avfp_count = 0
    alias_count = 0
    base_count = 0
    standalone_count = 0

    if raw_dir and raw_dir.is_dir():
        series_groups: dict[tuple[str, str], list[tuple[int, str, str]]] = collections.defaultdict(list)
        standalone_tasks: list[tuple[str, str, str, int, int, int]] = []
        avif_cache = cache_dir / "avif"
        avif_cache.mkdir(parents=True, exist_ok=True)

        for rel, dist_p in sorted(dist_files.items()):
            if not rel.endswith(".avif"):
                continue
            raw_png = raw_dir / Path(rel).with_suffix(".png")
            if not raw_png.is_file():
                continue
            m_sc = re.match(r"^scenes/(scene\d+|characterh\d+|characters\d+)_(\d+)\.avif$", rel)
            m_ch = re.match(r"^images/queens/characters/(character\d+)_(\d+)\.avif$", rel)
            if m_sc:
                series_groups[("scenes", m_sc.group(1))].append((int(m_sc.group(2)), str(raw_png), rel))
            elif m_ch:
                series_groups[("images/queens/characters", m_ch.group(1))].append((int(m_ch.group(2)), str(raw_png), rel))
            else:
                standalone_tasks.append((rel, str(raw_png), str(avif_cache), avif_quality, avif_alpha_quality, avif_speed))

        group_tasks = []
        for (sub, grp), items in sorted(series_groups.items()):
            items.sort(key=lambda x: x[0])
            group_tasks.append((sub, grp, items, str(cache_dir), avif_quality, avif_alpha_quality, avif_speed, max_patch_ratio))

        print(f"[avfp] Processing {len(group_tasks)} series groups + {len(standalone_tasks)} standalone images (q={avif_quality}, aq={avif_alpha_quality}, speed={avif_speed}, jobs={jobs})...", flush=True)
        with ProcessPoolExecutor(max_workers=jobs) as pool:
            done_g = 0
            for res_list in pool.map(_process_series_group, group_tasks):
                for item in res_list:
                    image_overrides[item["rel"]] = item
                    if item["kind"] == "avfp":
                        avfp_count += 1
                    elif item["kind"] == "alias":
                        alias_count += 1
                    else:
                        base_count += 1
                done_g += 1
                if done_g % 10 == 0 or done_g == len(group_tasks):
                    print(f"[avfp] groups {done_g}/{len(group_tasks)} (bases={base_count}, patches={avfp_count}, aliases={alias_count})", flush=True)

            for rel_avif, avif_bytes in pool.map(_encode_standalone_avif, standalone_tasks, chunksize=4):
                image_overrides[rel_avif] = {"rel": rel_avif, "kind": "full", "data": avif_bytes}
                standalone_count += 1

    # Assemble deduplicated blob table and metadata
    # Each blob is stored once keyed by sha256(payload_bytes)
    blob_list: list[bytes] = []
    blob_id_by_sha: dict[str, int] = {}
    entries_meta: list[tuple[str, str, int, int, tuple | None]] = []
    # tuple: (rel, mime, method, blob_id, avfp_extra=(basePath, x, y, w, h) | None)
    aliases: list[tuple[str, str]] = []

    br_saved = 0
    br_count = 0
    dedup_saved = 0
    dedup_count = 0

    def intern_blob(payload: bytes) -> int:
        nonlocal dedup_saved, dedup_count
        h = hashlib.sha256(payload).hexdigest()
        if h in blob_id_by_sha:
            dedup_saved += len(payload)
            dedup_count += 1
            return blob_id_by_sha[h]
        bid = len(blob_list)
        blob_list.append(payload)
        blob_id_by_sha[h] = bid
        return bid

    for rel in sorted(dist_files.keys()):
        p = dist_files[rel]
        ext = p.suffix.lower()
        mime = MIME_MAP.get(ext, "application/octet-stream")

        if rel in image_overrides:
            ov = image_overrides[rel]
            if ov["kind"] == "alias":
                aliases.append((rel, ov["base"]))
                continue
            elif ov["kind"] == "avfp":
                bid = intern_blob(ov["data"])
                x, y, w, h = ov["rect"]
                entries_meta.append((rel, "image/avif", METHOD_AVFP, bid, (ov["base"], x, y, w, h)))
                continue
            else:
                bid = intern_blob(ov["data"])
                entries_meta.append((rel, "image/avif", METHOD_RAW, bid, None))
                continue

        raw_bytes = p.read_bytes()
        method = METHOD_RAW
        payload = raw_bytes
        if ext in BROTLI_ELIGIBLE_EXTS and len(raw_bytes) >= 256:
            br_bytes = brotli_compress_bytes(brotli_bin, raw_bytes)
            if len(br_bytes) < len(raw_bytes) * 0.98:
                br_saved += len(raw_bytes) - len(br_bytes)
                br_count += 1
                method = METHOD_BROTLI
                payload = br_bytes
        bid = intern_blob(payload)
        entries_meta.append((rel, mime, method, bid, None))

    # Resolve pixel-identical aliases to point directly to their base entry
    meta_by_rel = {e[0]: e for e in entries_meta}
    for rel, base_rel in aliases:
        base_entry = meta_by_rel[base_rel]
        entries_meta.append((rel, base_entry[1], base_entry[2], base_entry[3], base_entry[4]))

    # Compute exact offsets with Brotli-11 compressed JSON index (converges in 2 passes)
    blob_offsets: list[int] = [0] * len(blob_list)
    data_start = HEADER_SIZE
    index_br = b""
    for _ in range(6):
        cursor = data_start
        for bid, blob in enumerate(blob_list):
            blob_offsets[bid] = cursor
            cursor += len(blob)

        files_index: dict[str, list] = {}
        for rel, mime, method, bid, avfp_extra in sorted(entries_meta, key=lambda x: x[0]):
            off = blob_offsets[bid]
            sz = len(blob_list[bid])
            if method == METHOD_AVFP and avfp_extra is not None:
                base_rel, x, y, w, h = avfp_extra
                files_index[rel] = [off, sz, mime, METHOD_AVFP, base_rel, x, y, w, h]
            else:
                files_index[rel] = [off, sz, mime, method]

        idx_json = json.dumps({"v": 2, "files": files_index}, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        index_br = brotli_compress_bytes(brotli_bin, idx_json)
        next_start = HEADER_SIZE + len(index_br)
        if next_start == data_start:
            break
        data_start = next_start
    else:
        # Pad 64 bytes if brotli length oscillates by 1-2 bytes across offset digit shifts
        data_start = HEADER_SIZE + len(index_br) + 64
        cursor = data_start
        for bid, blob in enumerate(blob_list):
            blob_offsets[bid] = cursor
            cursor += len(blob)
        files_index = {}
        for rel, mime, method, bid, avfp_extra in sorted(entries_meta, key=lambda x: x[0]):
            off = blob_offsets[bid]
            sz = len(blob_list[bid])
            if method == METHOD_AVFP and avfp_extra is not None:
                base_rel, x, y, w, h = avfp_extra
                files_index[rel] = [off, sz, mime, METHOD_AVFP, base_rel, x, y, w, h]
            else:
                files_index[rel] = [off, sz, mime, method]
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
    sw_text = (
        SW_JS_TEMPLATE.replace("__PAK_NAME_JSON__", json.dumps(pak_name))
        .replace("__PAK_VERSION_JSON__", json.dumps(pak_sha12))
    )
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
        "file_count": len(entries_meta),
        "unique_blobs": len(blob_list),
        "index_br_bytes": len(index_br),
        "avfp_bases": base_count,
        "avfp_patches": avfp_count,
        "avfp_aliases": alias_count,
        "standalone_avif": standalone_count,
        "br_count": br_count,
        "br_saved": br_saved,
        "dedup_count": dedup_count,
        "dedup_saved": dedup_saved,
        "has_pinned": has_pinned,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Pack Queens Casino into ultra-compact QPK2 queen.xip + SW loader.")
    ap.add_argument("--dist", type=Path, default=DEFAULT_DIST)
    ap.add_argument("--raw", type=Path, default=DEFAULT_RAW, help="Lossless raw renderer dir for AVFP diffing")
    ap.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--name", type=str, default=DEFAULT_NAME)
    ap.add_argument("--avif-quality", type=int, default=45)
    ap.add_argument("--avif-alpha-quality", type=int, default=70)
    ap.add_argument("--avif-speed", type=int, default=4)
    ap.add_argument("--max-patch-ratio", type=float, default=0.45)
    ap.add_argument("--jobs", type=int, default=min(10, max(1, (os.cpu_count() or 4) - 2)))
    args = ap.parse_args(argv)

    info = pack_xip(
        args.dist.resolve(),
        args.raw.resolve() if args.raw and args.raw.exists() else None,
        args.cache_dir.resolve(),
        args.out.resolve(),
        args.name,
        args.avif_quality,
        args.avif_alpha_quality,
        args.avif_speed,
        args.max_patch_ratio,
        args.jobs,
    )
    print("\n=== Queens Casino QPK2 (.xip) Pack Summary ===")
    print(f"Archive      : {info['pak_path']} ({info['pak_bytes'] / 1024 / 1024:.2f} MB)")
    print(f"Entries      : {info['file_count']} files -> {info['unique_blobs']} unique blobs (index.br {info['index_br_bytes'] / 1024:.1f} KB)")
    print(f"AVFP series  : {info['avfp_bases']} bases, {info['avfp_patches']} patches, {info['avfp_aliases']} exact aliases; {info['standalone_avif']} standalone AVIFs")
    print(f"Brotli -q 11 : {info['br_count']} files (saved {info['br_saved'] / 1024 / 1024:.2f} MB)")
    print(f"Deduplicated : {info['dedup_count']} duplicate refs (saved {info['dedup_saved'] / 1024:.1f} KB)")
    print(f"Pinned save  : {'included (web/pinned_save.js)' if info['has_pinned'] else 'none'}")
    print(f"Loader       : {args.out.resolve() / 'index.html'} + sw.js")
    return 0


if __name__ == "__main__":
    sys.exit(main())
