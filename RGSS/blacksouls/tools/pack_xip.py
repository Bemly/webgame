#!/usr/bin/env python3
"""BLACK SOULS QPK1 (.xip) 打包器 + 引擎外置加载器生成器。

产物（默认 dist-pak/）：
    index.html            入口选择页（bs1 / bs2）
    sw.js                 Service Worker：/bsN/assets/* → 对 .xip 的 Range 读 + 条目级 brotli 解压
    blacksouls.xip        BS1 资源（QPK1，条目级 brotli）
    blacksouls2.xip       BS2 资源
    engine/               引擎外置，两作共用，只放 .br：Game.wasm.br / Game.js.br /
                          urge-helper.js.br / urge-tools.js.br / async_mapping_bsN.br
                          （+ 不压缩的 index.html 页面壳）；解压全由 SW 做
    bs1/index.html        首次访问的引导页：注册 SW → reload → 由 SW 返回引擎页面
    bs2/index.html        同上

二进制布局（与 softpal / queens-casino 的 QPK1 兼容，条目多一个 raw_len 字段）：
    Bytes 0..4    b"QPK1"
    Bytes 4..8    uint32 LE — UTF-8 JSON 索引长度
    Bytes 8..12   uint32 LE — 条目数
    Bytes 12..16  uint32 LE — 保留 0
    Bytes 16..    UTF-8 JSON {"v":1,"game":"<slug>","files":{"rel/path":[off,stored_len,mime,encoding,raw_len]}}
    ...           条目字节首尾相接（encoding="br" 时是 brotli 流，否则原样）

条目级 brotli 的取舍（本机实测，BS1 资源）：
    .rvdata2 省 86.6% / .ttf 省 37.3% / .wav 省 35.6%  → 值得编
    .avif 0.1% / .webp 0.0% / .avfd 0.7% / .ogg 1.4%  → 已经是熵编码，编了白烧 CPU
所以默认 `--br-mode auto` 只压「文本/数据/字体/无损音频」类，媒体类原样存。

解压只在浏览器侧做（DecompressionStream('brotli')），Firefox/Zen 支持，Chrome 不支持；
本方案的目标浏览器就是 Zen/Firefox。

用法：
    python3 tools/pack_xip.py                 # 两作 + 引擎 + 加载器，全部重做
    python3 tools/pack_xip.py --only bs1      # 只重打 BS1 的 xip
    python3 tools/pack_xip.py --skip-xip      # 只刷新引擎与加载器
    python3 tools/pack_xip.py --br-mode off   # 条目不压（跟旧版行为一致）
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # RGSS/blacksouls
WEB_DIR = ROOT / "urge" / "web"
GAMES_DIR = ROOT / "games"
DEFAULT_DIST = ROOT / "dist-pak"

MAGIC = b"QPK1"
HEADER_SIZE = 16

GAMES = {
    "bs1": {
        "title": "BLACK SOULS",
        "assets": "bs1-compressed",
        "mapping": "async_mapping_bs1_compressed.js",
        "xip": "blacksouls.xip",
    },
    "bs2": {
        "title": "BLACK SOULS II",
        "assets": "bs2-compressed",
        "mapping": "async_mapping_bs2_compressed.js",
        "xip": "blacksouls2.xip",
    },
}

# 引擎外置：只放 .br。解压统一由 SW 的 DecompressionStream('brotli') 做，
# 跟 xip 条目是同一个前提（Zen/Firefox），所以不再保留 raw 兜底。
# index.html 例外：SW 接管后要返回的页面壳本身，27 KB，没必要压。
ENGINE_FILES = [
    "index.html",
    "Game.js.br",
    "Game.wasm.br",
    "urge-helper.js.br",
    "urge-tools.js.br",
]

MIME_BY_EXT = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json; charset=utf-8",
    ".wasm": "application/wasm",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".ttc": "font/collection",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".avif": "image/avif",
    ".avfd": "application/octet-stream",
    ".ogg": "audio/ogg",
    ".opus": "audio/opus",
    ".mp3": "audio/mpeg",
    ".wav": "audio/wav",
    ".mid": "audio/midi",
    ".ini": "text/plain; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".rvdata2": "application/octet-stream",
    ".rvdata": "application/octet-stream",
}

# 熵编码媒体：brotli 再压省不到 1%，默认跳过
BR_SKIP_EXTS = {".avif", ".webp", ".ogg", ".opus", ".jpg", ".jpeg", ".png", ".ogv", ".mp4", ".webm"}
# 值得压的：Ruby Marshal 数据、字体、无损音频、文本
BR_WANT_EXTS = {".rvdata2", ".rvdata", ".ttf", ".otf", ".ttc", ".wav", ".mp3", ".mid",
                ".txt", ".ini", ".json", ".xml", ".rb", ".csv"}

SKIP_NAMES = {".DS_Store", "Thumbs.db", "desktop.ini"}


@dataclass
class Entry:
    rel: str
    path: Path
    mime: str
    raw_len: int
    stored_len: int
    encoding: str = ""
    tmp: Path | None = None


def mime_of(path: Path) -> str:
    return MIME_BY_EXT.get(path.suffix.lower(), "application/octet-stream")


def human(n: float) -> str:
    return f"{n / 1048576:.2f} MiB"


def load_mapping_paths(mapping_path: Path) -> list[str]:
    txt = mapping_path.read_text(encoding="utf-8")
    body = txt[txt.index("{"): txt.rindex("}") + 1]
    body = re.sub(r",(\s*})", r"\1", body)      # 生成器会留尾逗号
    return sorted({entry["path"] for entry in json.loads(body).values()})


def collect(assets_dir: Path, mapping_path: Path | None) -> list[tuple[str, Path]]:
    """按 async_mapping 的条目列表收集文件。

    资源目录里还留着给旧的多文件部署用的 `.br` 旁路文件（Data/*.rvdata2.br 之类），
    游戏从来不会请求它们，所以默认只打 mapping 真正引用的那些。
    """
    if mapping_path is not None:
        missing: list[str] = []
        pairs: list[tuple[str, Path]] = []
        for rel in load_mapping_paths(mapping_path):
            path = assets_dir / rel
            if not path.is_file():
                missing.append(rel)
                continue
            pairs.append((rel, path))
        if missing:
            raise SystemExit(f"mapping 里引用了 {len(missing)} 个不存在的文件，例如: {missing[:5]}")
        return pairs

    pairs = []
    for path in sorted(assets_dir.rglob("*")):
        if not path.is_file():
            continue
        if path.name in SKIP_NAMES or path.name.startswith("._"):
            continue
        pairs.append((path.relative_to(assets_dir).as_posix(), path))
    pairs.sort(key=lambda p: p[0])
    return pairs


def should_brotli(path: Path, br_mode: str) -> bool:
    if br_mode == "off":
        return False
    ext = path.suffix.lower()
    if br_mode == "all":
        return True
    if ext in BR_SKIP_EXTS:
        return False
    if ext in BR_WANT_EXTS:
        return True
    return path.stat().st_size <= 256 * 1024       # 小文件顺手压，开销可忽略


def compress_one(job: tuple[str, str, str]) -> tuple[str, str | None, int, int, str]:
    rel, path_str, tmp_dir = job
    path = Path(path_str)
    out = Path(tmp_dir) / (hashlib.sha1(rel.encode("utf-8")).hexdigest() + ".br")
    with out.open("wb") as fh:
        subprocess.run(["brotli", "-q", "11", "-c", path_str], stdout=fh, check=True)
    raw_len = path.stat().st_size
    stored = out.stat().st_size
    if stored >= raw_len:            # 压不小就存原字节
        out.unlink(missing_ok=True)
        return (rel, None, raw_len, raw_len, "")
    return (rel, str(out), raw_len, stored, "br")


def build_index(entries: list[Entry], slug: str) -> bytes:
    """索引长度会反过来影响偏移，迭代到不动点。"""
    index_len = 0
    payload = b""
    for _ in range(8):
        base = HEADER_SIZE + index_len
        files: dict[str, list] = {}
        cursor = base
        for e in entries:
            files[e.rel] = [cursor, e.stored_len, e.mime, e.encoding, e.raw_len]
            cursor += e.stored_len
        payload = json.dumps(
            {"v": 1, "game": slug, "files": files},
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        if len(payload) == index_len:
            return payload
        index_len = len(payload)
    raise RuntimeError("QPK1 索引偏移没有收敛（8 轮）")


def pack(assets_dir: Path, out_path: Path, slug: str, mapping_path: Path | None,
         br_mode: str = "auto", quiet: bool = False) -> dict:
    if not assets_dir.is_dir():
        raise SystemExit(f"资源目录不存在: {assets_dir}")
    if br_mode != "off" and shutil.which("brotli") is None:
        raise SystemExit("找不到 brotli 命令行（brew install brotli），或改用 --br-mode off")

    t0 = time.time()
    pairs = collect(assets_dir, mapping_path)
    raw_total = sum(p.stat().st_size for _rel, p in pairs)

    with tempfile.TemporaryDirectory(prefix="bxip-") as tmp_dir:
        jobs = [(rel, str(path), tmp_dir) for rel, path in pairs if should_brotli(path, br_mode)]
        results: dict[str, tuple[str | None, int, int, str]] = {}
        if jobs:
            workers = min(os.cpu_count() or 4, len(jobs))
            if not quiet:
                print(f"  [{slug}] brotli -q 11: {len(jobs)} 个条目，{workers} 路并行", flush=True)
            done = 0
            with ThreadPoolExecutor(max_workers=workers) as pool:
                for rel, tmp, raw_len, stored_len, enc in pool.map(compress_one, jobs):
                    results[rel] = (tmp, raw_len, stored_len, enc)
                    done += 1
                    if not quiet and done % 100 == 0:
                        print(f"  [{slug}] 压缩 {done}/{len(jobs)}", flush=True)

        entries: list[Entry] = []
        for rel, path in pairs:
            raw_len = path.stat().st_size
            mime = mime_of(path)
            got = results.get(rel)
            if got and got[3] == "br":
                tmp, _rl, stored_len, enc = got
                entries.append(Entry(rel, path, mime, raw_len, stored_len, enc, Path(tmp)))
            else:
                entries.append(Entry(rel, path, mime, raw_len, raw_len, ""))

        payload = build_index(entries, slug)
        stored_total = sum(e.stored_len for e in entries)

        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_out = out_path.with_suffix(out_path.suffix + ".tmp")
        with tmp_out.open("wb") as fh:
            fh.write(MAGIC)
            fh.write(struct.pack("<III", len(payload), len(entries), 0))
            fh.write(payload)
            written = 0
            for i, e in enumerate(entries, 1):
                src = e.tmp if e.tmp is not None else e.path
                with src.open("rb") as sf:
                    shutil.copyfileobj(sf, fh, 1024 * 1024)
                written += e.stored_len
                if not quiet and (i % 400 == 0 or i == len(entries)):
                    print(f"  [{slug}] 落盘 {i}/{len(entries)}, {human(written)}", flush=True)
        tmp_out.replace(out_path)

    size = out_path.stat().st_size
    br_entries = sum(1 for e in entries if e.encoding == "br")
    report = {
        "slug": slug,
        "xip": out_path.name,
        "entries": len(entries),
        "br_entries": br_entries,
        "raw_bytes": raw_total,
        "stored_bytes": stored_total,
        "file_bytes": size,
        "seconds": time.time() - t0,
    }
    print(
        f"[{slug}] {out_path.name}: {len(entries)} 条目（{br_entries} 条 brotli）, "
        f"资源 {human(raw_total)} -> 条目 {human(stored_total)}"
        f"（-{100 * (1 - stored_total / raw_total):.1f}%）, 成品 {human(size)}, "
        f"{report['seconds']:.1f}s",
        flush=True,
    )
    return report


SW_TEMPLATE = r"""/* BLACK SOULS QPK1 (.xip) Range-streaming Service Worker — 引擎外置，两作共用 */
'use strict';

const MAGIC = 'QPK1';
const GAMES = __GAMES__;

const SCOPE = new URL(self.registration.scope);
const indexes = new Map();      // slug -> { files, pak }
const loading = new Map();      // slug -> Promise

function url(path) {
  return new URL(path, SCOPE).href;
}

async function fetchRange(target, start, end) {
  const res = await fetch(target, {
    headers: { Range: 'bytes=' + start + '-' + end },
    cache: 'default',
  });
  if (res.status !== 206 && res.status !== 200) {
    throw new Error('Range ' + start + '-' + end + ' failed: HTTP ' + res.status);
  }
  const buf = await res.arrayBuffer();
  // 服务器不支持 Range 时只能整包拿回来再切片
  return res.status === 200 ? buf.slice(start, end + 1) : buf;
}

async function ensureIndex(slug) {
  const cached = indexes.get(slug);
  if (cached) return cached;
  let pending = loading.get(slug);
  if (!pending) {
    const game = GAMES[slug];
    const pak = url(game.xip);
    pending = (async () => {
      const hdr = await fetchRange(pak, 0, 15);
      const bytes = new Uint8Array(hdr);
      const magic = String.fromCharCode(bytes[0], bytes[1], bytes[2], bytes[3]);
      if (magic !== MAGIC) throw new Error('bad archive magic: ' + magic + ' (' + game.xip + ')');
      const view = new DataView(hdr);
      const indexLen = view.getUint32(4, true);
      const idxBuf = await fetchRange(pak, 16, 16 + indexLen - 1);
      const parsed = JSON.parse(new TextDecoder('utf-8').decode(idxBuf));
      const out = { files: parsed.files || {}, pak };
      indexes.set(slug, out);
      return out;
    })().catch((err) => {
      loading.delete(slug);
      throw err;
    });
    loading.set(slug, pending);
  }
  return pending;
}

async function inflateBrotli(buf) {
  const stream = new Blob([buf]).stream().pipeThrough(new DecompressionStream('brotli'));
  return await new Response(stream).arrayBuffer();
}

/* index.html 是不压缩的页面壳，原样转发。
   重建 Response 并剥掉 Content-Encoding：SW 内 fetch 拿到的 body 已经解码，
   若把带 Content-Encoding 的响应原样交给页面，部分浏览器会尝试二次解码。 */
async function passThrough(target) {
  const res = await fetch(target);
  const headers = new Headers(res.headers);
  headers.delete('Content-Encoding');
  headers.delete('Content-Length');
  return new Response(res.body, { status: res.status, statusText: res.statusText, headers });
}

/* 引擎文件：磁盘上只有 .br，SW 负责解压后按原始 MIME 交出去。
   Game.wasm 是 15.83 MiB，解压结果缓存在 SW 内存里，刷新页面不重复解。 */
const ENGINE_MIME = {
  '.js': 'text/javascript; charset=utf-8',
  '.mjs': 'text/javascript; charset=utf-8',
  '.wasm': 'application/wasm',
};
const engineCache = new Map();     // url -> ArrayBuffer（解压后）

async function serveEngine(rel) {
  const target = url('engine/' + rel + '.br');
  let body = engineCache.get(target);
  if (!body) {
    const res = await fetch(target);
    if (!res.ok) {
      return new Response('engine file missing: ' + rel + '.br (HTTP ' + res.status + ')', {
        status: 404,
        headers: { 'Content-Type': 'text/plain; charset=utf-8' },
      });
    }
    body = await inflateBrotli(await res.arrayBuffer());
    engineCache.set(target, body);
  }
  const ext = rel.slice(rel.lastIndexOf('.'));
  return new Response(body, {
    status: 200,
    headers: {
      'Content-Type': ENGINE_MIME[ext] || 'application/octet-stream',
      'Content-Length': String(body.byteLength),
      'Cache-Control': 'no-cache',
    },
  });
}

async function serveAsset(slug, rel, request) {
  const { files, pak } = await ensureIndex(slug);
  const entry = files[rel];
  if (!entry) {
    return new Response('asset not in ' + GAMES[slug].xip + ': ' + rel, {
      status: 404,
      headers: { 'Content-Type': 'text/plain; charset=utf-8' },
    });
  }
  const [offset, storedLen, mime, encoding, rawLen] = entry;
  const type = mime || 'application/octet-stream';
  const packed = encoding === 'br';
  const rangeHeader = request.headers.get('Range');

  // 只有未压缩条目能走 Range；压缩条目解压后无法定位字节区间
  if (rangeHeader && !packed) {
    const m = /^bytes=(\d*)-(\d*)$/.exec(rangeHeader.trim());
    if (m) {
      let start = 0;
      let end = storedLen - 1;
      if (m[1]) {
        start = parseInt(m[1], 10);
        end = m[2] ? parseInt(m[2], 10) : storedLen - 1;
      } else if (m[2]) {
        start = Math.max(0, storedLen - parseInt(m[2], 10));
      }
      end = Math.min(end, storedLen - 1);
      if (start > end || start >= storedLen) {
        return new Response(null, {
          status: 416,
          headers: { 'Content-Range': 'bytes */' + storedLen },
        });
      }
      const span = end - start + 1;
      const body = request.method === 'HEAD'
        ? null
        : await fetchRange(pak, offset + start, offset + end);
      return new Response(body, {
        status: 206,
        headers: {
          'Content-Type': type,
          'Content-Length': String(span),
          'Content-Range': 'bytes ' + start + '-' + end + '/' + storedLen,
          'Accept-Ranges': 'bytes',
          'Cache-Control': 'no-cache',
        },
      });
    }
  }

  if (request.method === 'HEAD') {
    return new Response(null, {
      status: 200,
      headers: {
        'Content-Type': type,
        'Content-Length': String(rawLen),
        'Accept-Ranges': packed ? 'none' : 'bytes',
      },
    });
  }

  let body = await fetchRange(pak, offset, offset + storedLen - 1);
  if (packed) body = await inflateBrotli(body);
  return new Response(body, {
    status: 200,
    headers: {
      'Content-Type': type,
      'Content-Length': String(body.byteLength),
      'Accept-Ranges': packed ? 'none' : 'bytes',
      'Cache-Control': 'no-cache',
    },
  });
}

self.addEventListener('install', () => {
  self.skipWaiting();
});

self.addEventListener('activate', (event) => {
  event.waitUntil(self.clients.claim());
});

self.addEventListener('message', (event) => {
  const msg = event.data;
  if (msg && msg.type === 'PING' && event.ports && event.ports[0]) {
    const slug = GAMES[msg.game] ? msg.game : 'bs1';
    ensureIndex(slug)
      .then((d) => event.ports[0].postMessage({ ok: true, entries: Object.keys(d.files).length }))
      .catch((err) => event.ports[0].postMessage({ ok: false, error: String(err) }));
  }
});

self.addEventListener('fetch', (event) => {
  const request = event.request;
  if (request.method !== 'GET' && request.method !== 'HEAD') return;

  const target = new URL(request.url);
  if (target.origin !== SCOPE.origin) return;
  if (!target.pathname.startsWith(SCOPE.pathname)) return;

  const relPath = decodeURIComponent(target.pathname.slice(SCOPE.pathname.length));
  const m = /^(bs[0-9]+)\/(.*)$/.exec(relPath);
  if (!m) return;                              // 根选择页、sw.js、.xip 本身一律放行
  const slug = m[1];
  const game = GAMES[slug];
  if (!game) return;
  const rel = m[2];

  // 页面壳与映射表由 SW 提供
  if (rel === '' || rel === 'index.html') {
    event.respondWith(passThrough(url('engine/index.html')));
    return;
  }
  if (rel === 'async_mapping.js') {
    event.respondWith(serveEngine(game.mapping));
    return;
  }
  // 资源走 xip
  if (rel.startsWith('assets/')) {
    event.respondWith(serveAsset(slug, rel.slice('assets/'.length), request));
    return;
  }
  // 引擎其余文件（Game.wasm / Game.js / urge-*.js）：磁盘上只有 .br，SW 解压后再交出去
  event.respondWith(serveEngine(rel));
});
"""

BOOTSTRAP_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
  html,body{margin:0;height:100%;background:#0b0b0d;color:#ddd;
    font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Noto Sans CJK SC",sans-serif;
    display:flex;align-items:center;justify-content:center}
  .box{max-width:520px;padding:28px 32px;text-align:center}
  h1{margin:0 0 10px;font-size:19px;font-weight:600;color:#eee}
  p{margin:6px 0;color:#9a9aa2;font-size:13px}
  code{color:#c8b273;font-size:12px}
  .err{color:#e06c6c}
</style>
</head>
<body>
<div class="box">
  <h1>__TITLE__</h1>
  <p id="msg">正在初始化离线资源层…</p>
  <p id="hint"><code>__XIP__</code> · 引擎外置共用</p>
</div>
<script>
(function () {
  var msg = document.getElementById('msg');
  var reloaded = sessionStorage.getItem('xip-boot-__SLUG__') === '1';
  if (!('serviceWorker' in navigator)) {
    msg.textContent = '此浏览器不支持 Service Worker，无法从 .xip 读取资源。';
    msg.className = 'err';
    return;
  }
  navigator.serviceWorker.register('/sw.js', { scope: '/' }).then(function (reg) {
    return navigator.serviceWorker.ready.then(function () { return reg; });
  }).then(function () {
    if (navigator.serviceWorker.controller) {
      // 已被 SW 接管：重新请求，本页会由 SW 换成真正的引擎页面
      sessionStorage.removeItem('xip-boot-__SLUG__');
      location.reload();
      return;
    }
    if (!reloaded) {
      sessionStorage.setItem('xip-boot-__SLUG__', '1');
      setTimeout(function () { location.reload(); }, 120);
      return;
    }
    msg.textContent = 'Service Worker 未接管页面，请硬刷新（Ctrl/Cmd+Shift+R）。';
    msg.className = 'err';
  }).catch(function (err) {
    msg.textContent = '资源层初始化失败: ' + err;
    msg.className = 'err';
  });
})();
</script>
</body>
</html>
"""

CHOOSER_TEMPLATE = r"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>BLACK SOULS · Web</title>
<style>
  :root{color-scheme:dark}
  html,body{margin:0;min-height:100%;background:radial-gradient(120% 80% at 50% 0%,#17171b 0%,#0a0a0c 60%);
    color:#ddd;font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI",Roboto,"Noto Sans CJK SC",sans-serif}
  .wrap{max-width:760px;margin:0 auto;padding:9vh 24px 60px}
  h1{margin:0 0 6px;font-size:26px;letter-spacing:.04em;font-weight:600}
  .sub{color:#8d8d96;font-size:13px;margin:0 0 26px}
  .grid{display:grid;gap:14px}
  a.card{display:block;padding:18px 20px;border:1px solid #2a2a31;border-radius:12px;
    background:linear-gradient(180deg,#151518,#101013);text-decoration:none;color:inherit;transition:.16s}
  a.card:hover{border-color:#4a4433;transform:translateY(-1px)}
  .t{font-size:17px;font-weight:600;color:#f0ece2}
  .m{font-size:12.5px;color:#8d8d96;margin-top:4px}
  .tag{display:inline-block;font-size:11px;color:#c8b273;border:1px solid #3c3524;
    border-radius:999px;padding:1px 8px;margin-left:8px;vertical-align:2px}
  footer{margin-top:26px;color:#63636b;font-size:12px;line-height:1.9}
  code{color:#a89a72}
</style>
</head>
<body>
<div class="wrap">
  <h1>BLACK SOULS</h1>
  <p class="sub">Web 移植 · URGE WASM（引擎外置共用，资源走单文件 .xip，条目级 brotli + Range）</p>
  <div class="grid">
    <a class="card" href="/bs1/index.html">
      <div class="t">BLACK SOULS<span class="tag">__SIZE_BS1__</span></div>
      <div class="m">1 代 · __ENTRIES_BS1__ 个资源条目 · 16 槽存档</div>
    </a>
    <a class="card" href="/bs2/index.html">
      <div class="t">BLACK SOULS II<span class="tag">__SIZE_BS2__</span></div>
      <div class="m">2 代 · __ENTRIES_BS2__ 个资源条目 · 16 槽存档</div>
    </a>
  </div>
  <footer>
    引擎 <code>engine/Game.wasm.br</code>（Brotli 3.33 MiB）两作共用；资源分别在
    <code>blacksouls.xip</code> / <code>blacksouls2.xip</code>，由 <code>sw.js</code> 按需 Range 读取，
    条目级 brotli 由浏览器的 <code>DecompressionStream('brotli')</code> 解压（Zen / Firefox）。<br>
    首次进入某个游戏会注册 Service Worker 并自动刷新一次；存档按 <code>bs1</code> / <code>bs2</code> 隔离。
  </footer>
</div>
</body>
</html>
"""


def emit_engine(dist: Path) -> None:
    engine = dist / "engine"
    engine.mkdir(parents=True, exist_ok=True)
    # mapping 只留 .br（SW 解压后当 async_mapping.js 交出去）
    names = list(ENGINE_FILES) + [g["mapping"] + ".br" for g in GAMES.values()]
    wanted = set(names)
    for name in names:
        src = WEB_DIR / name
        if not src.is_file():
            print(f"  ! 缺少引擎文件: {name}", file=sys.stderr)
            continue
        shutil.copy2(src, engine / name)
    # 清掉上一版遗留（比如 raw Game.wasm / *.js）
    for stale in sorted(engine.iterdir()):
        if stale.is_file() and stale.name not in wanted:
            stale.unlink()
            print(f"  - 删除过时引擎文件: {stale.name}", flush=True)
    total = sum(p.stat().st_size for p in engine.iterdir() if p.is_file())
    print(f"[engine] {len(list(engine.iterdir()))} 个文件, {human(total)} -> {engine}", flush=True)


def xip_meta(path: Path) -> tuple[int, int]:
    """从 xip 头读出条目数（用于挑选页展示，避免依赖本次打包的报告）。"""
    try:
        with path.open("rb") as fh:
            head = fh.read(16)
        if len(head) < 16 or head[:4] != MAGIC:
            return 0, 0
        count = struct.unpack("<I", head[8:12])[0]
        return count, path.stat().st_size
    except OSError:
        return 0, 0


def emit_loader(dist: Path, reports: dict) -> None:
    games_js = {slug: {"xip": g["xip"], "mapping": g["mapping"]} for slug, g in GAMES.items()}
    (dist / "sw.js").write_text(
        SW_TEMPLATE.replace("__GAMES__", json.dumps(games_js, ensure_ascii=False, indent=2)),
        encoding="utf-8",
    )

    for slug, g in GAMES.items():
        boot = dist / slug / "index.html"
        boot.parent.mkdir(parents=True, exist_ok=True)
        boot.write_text(
            BOOTSTRAP_TEMPLATE.replace("__TITLE__", g["title"])
            .replace("__XIP__", g["xip"])
            .replace("__SLUG__", slug),
            encoding="utf-8",
        )

    info = {}
    for slug, g in GAMES.items():
        rep = reports.get(slug) or {}
        count, size = xip_meta(dist / g["xip"])
        info[slug] = {
            "size": human(rep.get("file_bytes", size)),
            "entries": str(rep.get("entries", count) or "—"),
        }

    (dist / "index.html").write_text(
        CHOOSER_TEMPLATE.replace("__SIZE_BS1__", info["bs1"]["size"])
        .replace("__SIZE_BS2__", info["bs2"]["size"])
        .replace("__ENTRIES_BS1__", info["bs1"]["entries"])
        .replace("__ENTRIES_BS2__", info["bs2"]["entries"]),
        encoding="utf-8",
    )
    print(f"[loader] index.html + sw.js + bs1/index.html + bs2/index.html -> {dist}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description="把 BLACK SOULS 资源打成 QPK1 .xip，并把引擎外置")
    ap.add_argument("--dist", type=Path, default=DEFAULT_DIST)
    ap.add_argument("--only", choices=sorted(GAMES), default=None, help="只重打某一作的 xip")
    ap.add_argument("--skip-xip", action="store_true", help="不重打 xip，只刷新引擎与加载器")
    ap.add_argument("--br-mode", choices=["auto", "all", "off"], default="auto",
                    help="条目级 brotli：auto=只压值得压的（默认）, all=全压, off=不压")
    ap.add_argument("--no-mapping-filter", action="store_true",
                    help="不按 async_mapping 过滤，把资源目录里所有文件都打进去（含无用的 .br 旁路文件）")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    dist = args.dist.resolve()
    dist.mkdir(parents=True, exist_ok=True)

    reports: dict[str, dict] = {}
    if not args.skip_xip:
        targets = [args.only] if args.only else list(GAMES)
        for slug in targets:
            g = GAMES[slug]
            mapping = None if args.no_mapping_filter else WEB_DIR / g["mapping"]
            reports[slug] = pack(GAMES_DIR / g["assets"], dist / g["xip"], slug,
                                 mapping_path=mapping, br_mode=args.br_mode, quiet=args.quiet)

    emit_engine(dist)
    emit_loader(dist, reports)


if __name__ == "__main__":
    main()
