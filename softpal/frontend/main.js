// 浏览器端 SoftPAL（pal-vm WASM）：纯静态分发 + OPFS 缓存 + 引擎内同步 VFS。
//
// 资源链路：static/game.spk（逐条目压缩帧）--DecompressionStream--> OPFS
// 帧格式由 game.json 的 m 字段决定：0 原样、1 zstd、2 brotli（当前默认）。
// 单文件 game.bin -> blob URL -> 同步 XHR Range（引擎以阻塞方式读取）。
// 首次访问下载并解压落盘，之后直接用缓存，不再走网络。
const canvas = document.getElementById("sena-canvas");
const overlay = document.getElementById("overlay");
const statusEl = document.getElementById("status");
const progressBar = document.getElementById("progress-bar");
const errorPanel = document.getElementById("error-panel");
const errorText = document.getElementById("error-text");
const nlsSelect = document.getElementById("nls");

const GAME_ID = (new URLSearchParams(location.search).get("game") || "").trim();
const IS_LEGACY_G1 = GAME_ID === "tenmao1";
const BUNDLE_URL = GAME_ID ? `./games/${encodeURIComponent(GAME_ID)}/game.spk` : "./static/game.spk";
const MANIFEST_URL = GAME_ID ? `./games/${encodeURIComponent(GAME_ID)}/game.json` : "./static/game.json";
// tenmao1 沿用旧存储键以兼容已有 8123 本地存档；其余游戏按 game ID 彻底隔离。
const CACHE_DIR = (!GAME_ID || IS_LEGACY_G1) ? "sena-cache-v1" : `sena-cache-v1-${GAME_ID}`;
const CACHE_FILE = "game.bin";
const CACHE_STATE = "state.json";

const state = {
  manifest: null,
  byPath: new Map(),
  byLower: new Map(),
  dirs: new Map(),
  blobURL: null,
  started: false,
  readCount: 0,
  readBytes: 0,
  rotation: 0,
};

function setStatus(text, progress) {
  statusEl.textContent = text;
  if (typeof progress === "number") {
    progressBar.style.width = `${Math.max(4, Math.min(100, progress))}%`;
  }
}

function showError(error) {
  if (!error) return;
  const text = error && error.stack ? error.stack : String(error);
  if (!text || text === "undefined" || text === "[object Event]") return;
  errorText.textContent = text;
  errorPanel.hidden = false;
  console.error(error);
}

function normPath(path) {
  return String(path || "")
    .replace(/\\/g, "/")
    .split("/")
    .filter((part) => part && part !== ".")
    .join("/");
}

function lookup(path) {
  const normalized = normPath(path);
  if (!normalized) return null;
  return state.byPath.get(normalized) || state.byLower.get(normalized.toLowerCase()) || null;
}

// ---- 清单 ----
async function loadManifest() {
  setStatus("正在读取游戏清单…", 4);
  let response;
  try {
    response = await fetch(MANIFEST_URL, { cache: "no-cache" });
  } catch (err) {
    throw new Error(
      `读取 ${MANIFEST_URL} 失败：${err.message}\n` +
      `请用本地服务打开页面（./start.sh），不要直接双击 index.html。`
    );
  }
  if (!response.ok) {
    if (response.status === 404) {
      throw new Error(
        `${MANIFEST_URL} 不存在。\n` +
        `资源包是构建产物，不在仓库里，先打包：\n` +
        `  python3 tools/pack_game.py "<游戏目录>" softpal/games/${GAME_ID || "<游戏名>"}`
      );
    }
    throw new Error(`清单读取失败: HTTP ${response.status}`);
  }
  const manifest = await response.json();
  if (manifest.format !== "spk1") throw new Error(`未知清单格式: ${manifest.format}`);

  for (const entry of manifest.entries) {
    const path = normPath(entry.p);
    state.byPath.set(path, entry);
    state.byLower.set(path.toLowerCase(), entry);
    const parts = path.split("/");
    for (let i = 1; i < parts.length; i += 1) {
      const dir = parts.slice(0, i).join("/");
      if (!state.dirs.has(dir)) state.dirs.set(dir, new Set());
      state.dirs.get(dir).add(parts[i]);
    }
  }

  state.manifest = manifest;
  return manifest;
}

// ---- OPFS 缓存：解压后的游戏资源平铺成一个文件，按条目偏移写入 ----
async function cacheDir() {
  if (!navigator.storage || !navigator.storage.getDirectory) {
    throw new Error("当前浏览器不支持 OPFS，无法缓存游戏资源");
  }
  const root = await navigator.storage.getDirectory();
  return root.getDirectoryHandle(CACHE_DIR, { create: true });
}

async function readCacheState(dir) {
  try {
    const handle = await dir.getFileHandle(CACHE_STATE);
    return JSON.parse(await (await handle.getFile()).text());
  } catch {
    return null;
  }
}

async function writeCacheState(dir, value) {
  const handle = await dir.getFileHandle(CACHE_STATE, { create: true });
  const writable = await handle.createWritable();
  await writable.write(JSON.stringify(value));
  await writable.close();
}

// 帧格式 -> DecompressionStream 的格式名。0 表示原样存储，不需要解码器。
const CODEC_BY_METHOD = { 1: "zstd", 2: "brotli" };

function decoderFor(method, path) {
  const format = CODEC_BY_METHOD[method];
  if (!format) {
    throw new Error(`未知压缩方法 m=${method}（条目 ${path}），清单与前端版本不匹配`);
  }
  try {
    return new DecompressionStream(format);
  } catch (err) {
    throw new Error(
      `当前浏览器不支持 ${format} 解压（条目 ${path}）：${err.message}\n` +
      `游戏包用 ${format} 逐条目压缩，需要支持 DecompressionStream('${format}') 的浏览器：` +
      `Firefox / Zen。Chrome、Edge 目前不支持这两个格式。`
    );
  }
}

/// 开跑前一次性检查清单里用到的所有格式，避免解到一半才炸。
function assertCodecSupport(manifest) {
  const needed = new Set();
  for (const entry of manifest.entries) {
    const format = CODEC_BY_METHOD[entry.m];
    if (format) needed.add(format);
  }
  for (const format of needed) {
    try {
      new DecompressionStream(format);
    } catch (err) {
      throw new Error(
        `游戏包使用 ${format} 压缩，当前浏览器不支持该格式：${err.message}\n` +
        `请用 Firefox / Zen 打开（Chrome、Edge 暂未支持 Compression Streams 的 brotli/zstd）。`
      );
    }
  }
}

async function inflateFrame(response, entry) {
  if (entry.m === 0) {
    return new Uint8Array(await response.arrayBuffer());
  }
  if (!response.body) throw new Error(`响应无 body: ${entry.p}`);
  const reader = response.body.pipeThrough(decoderFor(entry.m, entry.p)).getReader();
  const out = new Uint8Array(entry.n);
  let filled = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    if (filled + value.byteLength > out.length) {
      throw new Error(`解压数据超出声明大小: ${entry.p}`);
    }
    out.set(value, filled);
    filled += value.byteLength;
  }
  if (filled !== entry.n) {
    throw new Error(`解压长度不符: ${entry.p} ${filled} != ${entry.n}`);
  }
  return out;
}

/// 返回可直接用于同步 XHR 的 blob URL。
async function ensureBundle(manifest) {
  const dir = await cacheDir();
  const handle = await dir.getFileHandle(CACHE_FILE, { create: true });
  const cached = await readCacheState(dir);
  // 按 (o, r, c) 去重：字体别名等共享同一压缩帧与落盘偏移，无需重复下载和解压。
  const seenSpans = new Set();
  const ordered = [];
  for (const entry of manifest.entries.slice().sort((a, b) => a.o - b.o)) {
    const spanKey = `${entry.o}:${entry.r}:${entry.c}`;
    if (seenSpans.has(spanKey)) continue;
    seenSpans.add(spanKey);
    ordered.push(entry);
  }

  let done = 0;
  if (cached && cached.version === manifest.version && cached.packed === manifest.packed) {
    done = Math.min(cached.done | 0, ordered.length);
  }

  if (done < ordered.length) {
    if (done === 0) {
      setStatus(`首次载入：准备下载 ${(manifest.packed / 1048576).toFixed(1)} MB…`, 6);
    } else {
      setStatus(`继续下载：已完成 ${done}/${ordered.length} 个资源`, 6);
    }
    const writable = await handle.createWritable({ keepExistingData: done > 0 });
    try {
      for (let index = done; index < ordered.length; index += 1) {
        const entry = ordered[index];
        const end = entry.o + entry.c - 1;
        const response = await fetch(BUNDLE_URL, {
          headers: { Range: `bytes=${entry.o}-${end}` },
          cache: "no-store",
        });
        if (response.status !== 206) {
          throw new Error(`资源分片下载失败 HTTP ${response.status}: ${entry.p}`);
        }
        const raw = await inflateFrame(response, entry);
        await writable.write({ type: "write", position: entry.r, data: raw });
        done = index + 1;
        await writeCacheState(dir, {
          version: manifest.version,
          packed: manifest.packed,
          done,
        });
        const ratio = (entry.o + entry.c) / manifest.packed;
        setStatus(
          `正在解包资源 ${done}/${ordered.length} · ${entry.p} ` +
            `(${((entry.o + entry.c) / 1048576).toFixed(1)} / ${(manifest.packed / 1048576).toFixed(1)} MB)`,
          8 + ratio * 62,
        );
      }
    } finally {
      await writable.close();
    }
  } else {
    setStatus("命中本地缓存…", 70);
  }

  const file = await handle.getFile();
  if (file.size < manifest.raw) {
    // 缓存被截断（配额回收/写入中断）：作废标记，让下次重新解包。
    await writeCacheState(dir, { version: "", packed: 0, done: 0 });
    throw new Error(`本地缓存不完整：${file.size} < ${manifest.raw}，请刷新重试`);
  }
  state.blobURL = URL.createObjectURL(file);
  return state.blobURL;
}

// ---- 引擎同步读取（wasm 内阻塞调用） ----
function readRangeSync(path, offset, length) {
  const entry = lookup(path);
  if (!entry) throw new Error(`Sena 文件不存在: ${path}`);

  const start = Math.max(0, Math.floor(Number(offset) || 0));
  const want = Math.max(0, Math.floor(Number(length) || 0));
  const end = Math.min(entry.n, start + want);
  const span = Math.max(0, end - start);
  if (span === 0) return new Uint8Array(0);

  const xhr = new XMLHttpRequest();
  xhr.open("GET", state.blobURL, false);
  xhr.overrideMimeType("text/plain; charset=x-user-defined");
  xhr.setRequestHeader("Range", `bytes=${entry.r + start}-${entry.r + end - 1}`);
  xhr.send(null);
  if (xhr.status !== 206) {
    throw new Error(`Range 读取失败 HTTP ${xhr.status}: ${path}`);
  }

  const text = xhr.responseText || "";
  state.readCount += 1;
  state.readBytes += text.length;

  const out = new Uint8Array(span);
  for (let i = 0; i < out.length; i += 1) out[i] = text.charCodeAt(i) & 0xff;
  return out;
}

// ---- 存档：wasm 无文件系统，存 localStorage ----
const SAVE_PREFIX = (!GAME_ID || IS_LEGACY_G1) ? "sena.save:" : `sena.save:${GAME_ID}:`;
const SAVE_LIMIT = 4.5 * 1024 * 1024;

function bytesToBase64(bytes) {
  const chunk = 0x8000;
  let text = "";
  for (let i = 0; i < bytes.length; i += chunk) {
    text += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
  }
  return btoa(text);
}

function base64ToBytes(text) {
  const raw = atob(text);
  const out = new Uint8Array(raw.length);
  for (let i = 0; i < raw.length; i += 1) out[i] = raw.charCodeAt(i);
  return out;
}

function saveKey(path) {
  return SAVE_PREFIX + normPath(path);
}

function installSaveStore() {
  globalThis.senaHostSaveBlob = (path, bytes) => {
    const key = saveKey(path);
    if (bytes.length > SAVE_LIMIT) {
      console.warn(`存档过大，无法持久化: ${path} (${bytes.length} 字节)`);
      return false;
    }
    try {
      localStorage.setItem(key, bytesToBase64(bytes));
      return true;
    } catch (error) {
      console.warn("存档写入失败", path, error);
      return false;
    }
  };

  globalThis.senaHostLoadBlob = (path) => {
    const text = localStorage.getItem(saveKey(path));
    if (text === null) return undefined;
    try {
      return base64ToBytes(text);
    } catch (error) {
      console.warn("存档读取失败", path, error);
      return undefined;
    }
  };

  globalThis.senaHostHasBlob = (path) => localStorage.getItem(saveKey(path)) !== null;

  globalThis.senaHostRemoveBlob = (path) => {
    localStorage.removeItem(saveKey(path));
    return true;
  };
}

// ---- AVIF 静图：浏览器原生解码（异步），引擎下一帧重试同一次调用 ----
// 使用有上限的 LRU 缓存（96 MB），防止长流程/CG 鉴赏无限占用内存导致移动端 OOM。
const IMAGE_CACHE_MAX_BYTES = 96 * 1024 * 1024;
const imageReady = new Map();
const imageInflight = new Set();
let imageCacheBytes = 0;

function imageCacheGet(key) {
  const value = imageReady.get(key);
  if (value === undefined) return undefined;
  // 刷新 LRU 顺序
  imageReady.delete(key);
  imageReady.set(key, value);
  return value;
}

function imageCachePut(key, packed) {
  const prev = imageReady.get(key);
  if (prev !== undefined) {
    imageCacheBytes -= prev.byteLength;
    imageReady.delete(key);
  }
  imageReady.set(key, packed);
  imageCacheBytes += packed.byteLength;
  while (imageCacheBytes > IMAGE_CACHE_MAX_BYTES && imageReady.size > 1) {
    const oldestKey = imageReady.keys().next().value;
    const oldestVal = imageReady.get(oldestKey);
    imageReady.delete(oldestKey);
    imageCacheBytes -= oldestVal.byteLength;
  }
}

function imageKey(bytes) {
  let h1 = 0x811c9dc5;
  let h2 = 0x9e3779b9;
  for (let i = 0; i < bytes.length; i += 1) {
    const byte = bytes[i];
    h1 = Math.imul(h1 ^ byte, 0x01000193);
    h2 = Math.imul(h2 + byte, 0x85ebca6b) ^ (h2 >>> 13);
  }
  return `${bytes.length}:${h1 >>> 0}:${h2 >>> 0}`;
}

function imageMime(bytes) {
  if (bytes[0] === 0x89 && bytes[1] === 0x50) return "image/png";
  if (bytes[0] === 0xff && bytes[1] === 0xd8) return "image/jpeg";
  if (bytes[0] === 0x42 && bytes[1] === 0x4d) return "image/bmp";
  return "image/avif";
}

async function decodeImage(key, bytes) {
  try {
    const bitmap = await createImageBitmap(new Blob([bytes], { type: imageMime(bytes) }));
    const surface = new OffscreenCanvas(bitmap.width, bitmap.height);
    const ctx = surface.getContext("2d", { willReadFrequently: true });
    ctx.drawImage(bitmap, 0, 0);
    const pixels = ctx.getImageData(0, 0, bitmap.width, bitmap.height).data;
    const packed = new Uint8Array(8 + pixels.length);
    const view = new DataView(packed.buffer);
    view.setUint32(0, bitmap.width, true);
    view.setUint32(4, bitmap.height, true);
    packed.set(pixels, 8);
    bitmap.close();
    return packed;
  } catch (error) {
    console.error("AVIF 解码失败", error);
    return new Uint8Array(0);
  }
}

// ---- 音频解码桥：浏览器原生 OfflineAudioContext.decodeAudioData（支持 Ogg Opus / Vorbis / WAV / MP3）----
const AUDIO_CACHE_MAX_BYTES = 64 * 1024 * 1024;
const audioReady = new Map();
const audioInflight = new Set();
let audioCacheBytes = 0;

function audioCacheGet(key) {
  const value = audioReady.get(key);
  if (value === undefined) return undefined;
  audioReady.delete(key);
  audioReady.set(key, value);
  return value;
}

function audioCachePut(key, packed) {
  const prev = audioReady.get(key);
  if (prev !== undefined) {
    audioCacheBytes -= prev.byteLength;
    audioReady.delete(key);
  }
  audioReady.set(key, packed);
  audioCacheBytes += packed.byteLength;
  while (audioCacheBytes > AUDIO_CACHE_MAX_BYTES && audioReady.size > 1) {
    const oldestKey = audioReady.keys().next().value;
    const oldestVal = audioReady.get(oldestKey);
    audioReady.delete(oldestKey);
    audioCacheBytes -= oldestVal.byteLength;
  }
}

/// 从 Ogg 头（OpusHead / Vorbis）读原始采样率，让 BGM.CSV 采样循环点 1:1 对齐。
function detectAudioSampleRate(bytes) {
  if (bytes.length >= 48 &&
      bytes[0] === 0x4f && bytes[1] === 0x67 && bytes[2] === 0x67 && bytes[3] === 0x53) {
    const segCount = bytes[26];
    const off = 27 + segCount;
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    // OpusHead: "OpusHead"(8) + ver(1) + ch(1) + preskip(2) + input_sample_rate(4 LE)
    if (off + 19 <= bytes.length &&
        bytes[off] === 0x4f && bytes[off + 1] === 0x70 && bytes[off + 2] === 0x75 && bytes[off + 3] === 0x73 &&
        bytes[off + 4] === 0x48 && bytes[off + 5] === 0x65 && bytes[off + 6] === 0x61 && bytes[off + 7] === 0x64) {
      const rate = view.getUint32(off + 12, true);
      if (rate >= 8000 && rate <= 96000) return rate;
      return 48000;
    }
    // Vorbis: "\x01vorbis"(7) + ver(4) + ch(1) + sample_rate(4 LE)
    if (off + 16 <= bytes.length &&
        bytes[off] === 0x01 && bytes[off + 1] === 0x76 && bytes[off + 2] === 0x6f && bytes[off + 3] === 0x72 &&
        bytes[off + 4] === 0x62 && bytes[off + 5] === 0x69 && bytes[off + 6] === 0x73) {
      const rate = view.getUint32(off + 12, true);
      if (rate >= 8000 && rate <= 96000) return rate;
    }
  }
  return 44100;
}

async function decodeAudio(bytes) {
  try {
    const targetRate = detectAudioSampleRate(bytes);
    const OfflineCtx = window.OfflineAudioContext || window.webkitOfflineAudioContext;
    let ctx;
    try {
      ctx = new OfflineCtx(1, 1, targetRate);
    } catch {
      ctx = new OfflineCtx(1, 1, 48000);
    }
    const copy = bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength);
    const buf = await ctx.decodeAudioData(copy);
    const nFrames = buf.length;
    const ch0 = buf.getChannelData(0);
    const ch1 = buf.numberOfChannels > 1 ? buf.getChannelData(1) : ch0;
    const packed = new Uint8Array(8 + nFrames * 8);
    const view = new DataView(packed.buffer);
    view.setUint32(0, Math.round(buf.sampleRate), true);
    view.setUint32(4, nFrames, true);
    const floats = new Float32Array(packed.buffer, 8, nFrames * 2);
    for (let i = 0; i < nFrames; i += 1) {
      floats[i * 2] = ch0[i];
      floats[i * 2 + 1] = ch1[i];
    }
    return packed;
  } catch (error) {
    console.error("浏览器音频解码失败", error);
    return new Uint8Array(0);
  }
}

// ---- MP4 元数据：wasm 侧要 "W H 帧时长ms" ----
function fourCC(view, offset) {
  return String.fromCharCode(
    view.getUint8(offset),
    view.getUint8(offset + 1),
    view.getUint8(offset + 2),
    view.getUint8(offset + 3),
  );
}

function eachBox(view, start, end, visit) {
  let cursor = start;
  while (cursor + 8 <= end) {
    let size = view.getUint32(cursor);
    let header = 8;
    if (size === 1) {
      if (cursor + 16 > end) return;
      size = Number(view.getBigUint64(cursor + 8));
      header = 16;
    } else if (size === 0) {
      size = end - cursor;
    }
    if (size < header || cursor + size > end) return;
    if (visit(fourCC(view, cursor + 4), cursor + header, cursor + size) === true) return;
    cursor += size;
  }
}

function mp4Meta(bytes) {
  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  let width = 0;
  let height = 0;
  let timescale = 0;
  let sampleDelta = 0;

  const walk = (start, end) => {
    eachBox(view, start, end, (type, body, bodyEnd) => {
      if (type === "moov" || type === "trak" || type === "mdia" || type === "minf" || type === "stbl") {
        walk(body, bodyEnd);
      } else if (type === "mdhd") {
        const version = view.getUint8(body);
        const offset = body + (version === 1 ? 20 : 12);
        if (offset + 4 <= bodyEnd) timescale = view.getUint32(offset);
      } else if (type === "stts") {
        if (body + 16 <= bodyEnd && view.getUint32(body + 4) > 0) {
          sampleDelta = view.getUint32(body + 12);
        }
      } else if (type === "stsd") {
        const entry = body + 8;
        if (entry + 36 <= bodyEnd) {
          width = view.getUint16(entry + 32);
          height = view.getUint16(entry + 34);
        }
      }
    });
  };
  walk(0, view.byteLength);

  if (!width || !height || !timescale || !sampleDelta) return null;
  const frameMs = Math.max(1, Math.round((sampleDelta * 1000) / timescale));
  return `${width} ${height} ${frameMs}`;
}

function installVfs() {
  // 悬浮窗「文本语言」切换：按 sena.textVer 把 TEXT.DAT / Text.dat.offsets
  // 重定向到对应语言变体(data/TEXT.DAT.utf8<ver> / data/TEXT.DAT.offsets<ver>)。
  // 关键:必须返回「重定向后的真实路径」——readRangeSync 内部按自己的
  // lookup(path) 从 spk 定位,传入换过的 entry 对象是无效的。
  const textVariant = () => localStorage.getItem("sena.textVer") || "";
  const resolvePath = (path) => {
    const ver = textVariant();
    if (!ver) return path;
    const p = String(path).toLowerCase();
    if (p.endsWith("text.dat")) {
      const alt = `data/TEXT.DAT.utf8${ver}`;
      if (lookup(alt)) return alt;
    } else if (p.endsWith("text.dat.offsets")) {
      const alt = `data/TEXT.DAT.offsets${ver}`;
      if (lookup(alt)) return alt;
    }
    return path;
  };
  globalThis.senaFileExists = (path) => lookup(resolvePath(path)) !== null;
  globalThis.senaFileSize = (path) => {
    const entry = lookup(resolvePath(path));
    return entry ? entry.n : -1;
  };
  globalThis.senaReadFile = (path) => {
    const rp = resolvePath(path);
    const entry = lookup(rp);
    if (!entry) throw new Error(`Sena 文件不存在: ${path}`);
    return readRangeSync(rp, 0, entry.n);
  };
  globalThis.senaReadRange = (path, offset, length) =>
    readRangeSync(resolvePath(path), offset, length);

  globalThis.senaImageRequest = (bytes) => {
    const key = imageKey(bytes);
    const ready = imageCacheGet(key);
    if (ready !== undefined) return ready;
    if (!imageInflight.has(key)) {
      imageInflight.add(key);
      decodeImage(key, bytes.slice()).then((packed) => {
        imageInflight.delete(key);
        imageCachePut(key, packed);
      });
    }
    return null; // 还没解完：引擎回卷重试
  };

  globalThis.senaAudioRequest = (bytes) => {
    const key = imageKey(bytes);
    const ready = audioCacheGet(key);
    if (ready !== undefined) return ready;
    if (!audioInflight.has(key)) {
      audioInflight.add(key);
      decodeAudio(bytes.slice()).then((packed) => {
        audioInflight.delete(key);
        audioCachePut(key, packed);
      });
    }
    return null; // 还没解完：AudioSystem::update() 下一帧轮询
  };

  // 视频桥：H.264/HEVC-in-MP4 由 <video> 原生硬解；rVFC 抓帧经
  // senaVideoWriteView 直接写 wasm 共享槽（无逐帧 base64 往返）。
  const videoBridge = new Map();
  const disposeVideoState = (st) => {
    if (!st) return;
    if (st.video) {
      try {
        st.video.pause();
        st.video.removeAttribute("src");
        st.video.load();
        st.video.remove();
      } catch {}
      st.video = null;
    }
    if (st.blobUrl) {
      try { URL.revokeObjectURL(st.blobUrl); } catch {}
      st.blobUrl = null;
    }
    st.canvas = null;
    st.ctx = null;
  };
  globalThis.senaVideoPrepare = (name, bytes) => {
    const meta = mp4Meta(bytes);
    if (!meta) return null;
    // 替换同名视频或清理已结束的旧视频，防止 DOM 与 Blob URL 泄漏。
    if (videoBridge.has(name)) {
      disposeVideoState(videoBridge.get(name));
      videoBridge.delete(name);
    }
    if (videoBridge.size >= 4) {
      for (const [oldName, oldSt] of videoBridge.entries()) {
        if (oldSt.latestIdx === -2 || oldSt.video?.ended) {
          disposeVideoState(oldSt);
          videoBridge.delete(oldName);
        }
      }
    }
    const parts = meta.split(" ").map(Number);
    const w = parts[0], h = parts[1], durMs = parts[2];
    const st = {
      video: null, blobUrl: null, width: w, height: h, fps: 1000 / Math.max(durMs, 1),
      latestIdx: -1, latestPts: -1, started: false,
    };
    const blob = new Blob([bytes], { type: "video/mp4" });
    const blobUrl = URL.createObjectURL(blob);
    const v = document.createElement("video");
    v.src = blobUrl;
    v.muted = false;
    v.playsInline = true;
    v.preload = "auto";
    v.style.cssText = "position:fixed;left:-10px;top:-10px;width:2px;height:2px;opacity:0;pointer-events:none";
    document.body.appendChild(v);
    st.video = v;
    st.blobUrl = blobUrl;
    v.addEventListener("loadedmetadata", () => {
      if (st.started) return;
      st.started = true;
      if (globalThis.__sena && globalThis.__sena.senaVideoWriteView) {
        // View is re-acquired per frame inside onFrame; caching it here would
        // go stale the first time wasm memory grows.
        st.writeViewCapable = true;
      }
      v.play().catch((err) => console.error("[trace-video] play failed:", err));
      const onFrame = () => {
        const cur = videoBridge.get(name);
        if (!cur || cur.video !== v) return;
        const idx = Math.round(v.currentTime * st.fps);
        const pts = Math.round(v.currentTime * 1000);
        if (!st.canvas) {
          st.canvas = new OffscreenCanvas(st.width, st.height);
          st.ctx = st.canvas.getContext("2d", { willReadFrequently: true });
        }
        st.ctx.drawImage(v, 0, 0, st.width, st.height);
        const data = st.ctx.getImageData(0, 0, st.width, st.height).data;
        // The write view points into wasm linear memory. Growing the memory
        // detaches any previously captured view, so it must be re-acquired
        // every frame instead of being cached from loadedmetadata (the slot
        // address itself is stable across growth; only the JS view goes stale).
        // This keeps the zero-copy path: one small boundary call per frame
        // instead of a full-frame copy across the wasm-bindgen boundary.
        if (globalThis.__sena && globalThis.__sena.senaVideoWriteView) {
          const view = globalThis.__sena.senaVideoWriteView(name, st.width * st.height * 4);
          if (view) {
            view.set(data);
            if (globalThis.__sena && globalThis.__sena.senaVideoFrameCommit) {
              globalThis.__sena.senaVideoFrameCommit(name, idx, pts);
            }
            st.latestIdx = idx;
            st.latestPts = pts;
          }
        }
        if (!v.paused && !v.ended) v.requestVideoFrameCallback(onFrame);
      };
      st.onFrame = onFrame;
      v.requestVideoFrameCallback(onFrame);
    });
    v.addEventListener("ended", () => { st.latestIdx = -2; });
    videoBridge.set(name, st);
    return meta;
  };
  globalThis.senaVideoFrame = (name) => {
    const st = videoBridge.get(name);
    if (!st || !st.video) return "ENDED";
    if (st.video.ended || st.latestIdx === -2) return "ENDED";
    if (st.latestIdx < 0) return "EMPTY";
    return st.latestIdx + " " + st.latestPts;
  };
  globalThis.senaVideoRewind = (name) => {
    const st = videoBridge.get(name);
    if (!st || !st.video) return null;
    st.latestIdx = -1;
    st.latestPts = -1;
    st.video.currentTime = 0;
    st.video.play()
      .then(() => { if (st.onFrame) st.video.requestVideoFrameCallback(st.onFrame); })
      .catch((err) => console.error("[trace-video] rewind play failed:", err));
    return "OK";
  };
  globalThis.senaVideoSync = (name, playing, db) => {
    const st = videoBridge.get(name);
    if (!st || !st.video) return null;
    if (!playing) {
      if (!st.video.paused) st.video.pause();
    } else if (st.video.paused && !st.video.ended && st.started) {
      st.video.play()
        .then(() => { if (st.onFrame) st.video.requestVideoFrameCallback(st.onFrame); })
        .catch((err) => console.error("[trace-video] sync play failed:", err));
    }
    if (!Number.isNaN(db) && st.lastDb !== db) {
      st.lastDb = db;
      st.video.volume = Math.min(1, Math.max(0, Math.pow(10, db / 20)));
    }
    return "OK";
  };

  globalThis.senaListDir = (path) => {
    const dir = normPath(path);
    const children = state.dirs.get(dir);
    return children ? Array.from(children).sort() : [];
  };

  globalThis.senaKnownFileCount = () => state.byPath.size;
}

function fitCanvas() {
  // 画布铺满视口：16:9 内容按 contain 缩放，剩余部分由同色黑底吸收。
  // 旋转 90/270 时，可用宽高互换（旋转后占的是另一条边）。
  const rotation = state.rotation;
  const swapped = rotation % 180 !== 0;
  const availW = swapped ? window.innerHeight : window.innerWidth;
  const availH = swapped ? window.innerWidth : window.innerHeight;

  const scale = Math.min(availW / canvas.width, availH / canvas.height);
  const width = Math.max(1, Math.min(availW, Math.floor(canvas.width * scale)));
  const height = Math.max(1, Math.min(availH, Math.floor(canvas.height * scale)));

  canvas.style.width = `${width}px`;
  canvas.style.height = `${height}px`;
  canvas.style.maxWidth = `${availW}px`;
  canvas.style.maxHeight = `${availH}px`;
  canvas.style.transform = rotation ? `rotate(${rotation}deg)` : "";
  canvas.dataset.rotate = String(rotation);
  // 引擎靠这个值把视口坐标反变换回画布坐标（不能让它自己读 DOM：会强制布局）
  globalThis.__sena?.sena_set_rotation?.(rotation);
}

function setRotation(degrees, persist = true) {
  state.rotation = ((degrees % 360) + 360) % 360;
  if (persist) localStorage.setItem("sena.rotation", String(state.rotation));
  fitCanvas();
}

// 竖屏且窄屏（手机）默认把画面转 90°，当成横屏铺满；用户手动改过就以手动为准。
function initialRotation() {
  const saved = localStorage.getItem("sena.rotation");
  if (saved !== null) {
    const value = Number(saved);
    if (Number.isFinite(value)) return ((value % 360) + 360) % 360;
  }
  return window.matchMedia("(orientation: portrait) and (max-width: 900px)").matches ? 90 : 0;
}

// ---- 存档集合：localStorage 里的所有 sena.save:* 合起来算「一整份存档」 ----
// 游戏内的中断点/系统设置/CG 解锁表都在这一组键里，槽位和导入导出搬的就是它。
function saveKeys() {
  const keys = [];
  for (let i = 0; i < localStorage.length; i += 1) {
    const key = localStorage.key(i);
    if (key && key.startsWith(SAVE_PREFIX)) keys.push(key);
  }
  return keys;
}

function collectSaveSet() {
  const out = {};
  for (const key of saveKeys()) out[key.slice(SAVE_PREFIX.length)] = localStorage.getItem(key);
  return out;
}

function applySaveSet(map) {
  for (const key of saveKeys()) localStorage.removeItem(key);
  for (const [path, value] of Object.entries(map || {})) {
    if (typeof value === "string") localStorage.setItem(saveKey(path), value);
  }
}

// ---- 槽位：整份存档放 IndexedDB（localStorage 只有 5MB，多槽位装不下） ----
const SLOT_DB = (!GAME_ID || IS_LEGACY_G1) ? "sena-slot-db" : `sena-slot-db-${GAME_ID}`;
const SLOT_STORE = "slots";
let slotCache = [];
let activeSlotId = null;

function openSlotDb() {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(SLOT_DB, 1);
    request.onupgradeneeded = () => {
      const db = request.result;
      if (!db.objectStoreNames.contains(SLOT_STORE)) {
        db.createObjectStore(SLOT_STORE, { keyPath: "id", autoIncrement: true });
      }
    };
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function slotTx(mode, run) {
  const db = await openSlotDb();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(SLOT_STORE, mode);
    const store = tx.objectStore(SLOT_STORE);
    let result;
    try {
      result = run(store);
    } catch (error) {
      reject(error);
      return;
    }
    tx.oncomplete = () => {
      db.close();
      resolve(result && result.result !== undefined ? result.result : result);
    };
    tx.onerror = () => {
      db.close();
      reject(tx.error);
    };
  });
}

async function listSlots() {
  const all = await slotTx("readonly", (store) => store.getAll());
  slotCache = (all || []).sort((a, b) => b.updatedAt - a.updatedAt);
  return slotCache;
}

async function saveSlot(slot) {
  return slotTx("readwrite", (store) => (slot.id ? store.put(slot) : store.add(slot)));
}

async function dropSlot(id) {
  return slotTx("readwrite", (store) => store.delete(id));
}

function formatTime(ms) {
  const d = new Date(ms || Date.now());
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function slotSizeText(data) {
  let bytes = 0;
  for (const value of Object.values(data || {})) bytes += Math.ceil((value.length * 3) / 4);
  if (bytes >= 1048576) return `${(bytes / 1048576).toFixed(1)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

function setNote(text) {
  const el = document.getElementById("io-note");
  if (el) el.textContent = text;
}

async function refreshSlots() {
  const list = document.getElementById("slot-list");
  if (!list) return;
  try {
    await listSlots();
  } catch (error) {
    list.innerHTML = `<div class="slot-empty">IndexedDB 不可用：${error.message}</div>`;
    return;
  }
  if (!slotCache.length) {
    list.innerHTML = '<div class="slot-empty">还没有槽位。先玩一会儿，再点「存入当前进度」。</div>';
    return;
  }
  list.innerHTML = "";
  for (const slot of slotCache) {
    const box = document.createElement("div");
    box.className = "slot" + (slot.id === activeSlotId ? " active" : "");
    const count = Object.keys(slot.data || {}).length;
    box.innerHTML = `
      <div class="slot-name">${escapeHtml(slot.name || "未命名槽位")}</div>
      <div class="slot-meta">${formatTime(slot.updatedAt)} · ${slotSizeText(slot.data)} · ${count} 个文件</div>
      <div class="slot-actions">
        <button data-act="load">读取</button>
        <button data-act="overwrite">覆盖</button>
        <button data-act="download">导出</button>
        <button data-act="del">删除</button>
      </div>`;
    box.querySelector('[data-act="load"]').addEventListener("click", () => loadSlotIntoGame(slot));
    box.querySelector('[data-act="overwrite"]').addEventListener("click", () => overwriteSlot(slot));
    box.querySelector('[data-act="download"]').addEventListener("click", () => downloadSave(slot.name, slot.data));
    box.querySelector('[data-act="del"]').addEventListener("click", () => removeSlot(slot));
    list.appendChild(box);
  }
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"']/g, (ch) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch]
  ));
}

async function loadSlotIntoGame(slot) {
  const data = collectSaveSet();
  if (Object.keys(data).length) {
    const current = slotCache.find((s) => s.name === "自动备份（读取前）");
    const backup = current || { name: "自动备份（读取前）", data, createdAt: Date.now() };
    backup.data = data;
    backup.updatedAt = Date.now();
    await saveSlot(backup);
  }
  applySaveSet(slot.data);
  activeSlotId = slot.id;
  setNote(`已载入「${slot.name}」，正在重载游戏…`);
  setTimeout(() => window.location.reload(), 400);
}

async function overwriteSlot(slot) {
  slot.data = collectSaveSet();
  slot.updatedAt = Date.now();
  await saveSlot(slot);
  activeSlotId = slot.id;
  await refreshSlots();
  setNote(`已覆盖「${slot.name}」。`);
}

async function removeSlot(slot) {
  await dropSlot(slot.id);
  if (activeSlotId === slot.id) activeSlotId = null;
  await refreshSlots();
  setNote(`已删除「${slot.name}」。`);
}

function downloadSave(name, data) {
  const payload = {
    format: "sena-saveset",
    version: 1,
    game: state.manifest?.title || "sena",
    savedAt: Date.now(),
    name,
    data,
  };
  const blob = new Blob([JSON.stringify(payload)], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  const stamp = new Date().toISOString().slice(0, 19).replace(/[:T]/g, "-");
  a.href = url;
  a.download = `${(state.manifest?.title || "sena").slice(0, 24)}-${stamp}.sena.json`;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

async function importSaveFile(file) {
  const text = await file.text();
  const payload = JSON.parse(text);
  if (!payload || payload.format !== "sena-saveset" || typeof payload.data !== "object") {
    throw new Error("不是本游戏的存档文件（缺少 sena-saveset 标记）");
  }
  const name = payload.name || file.name.replace(/\.(sena\.)?json$/i, "");
  const record = {
    name: `${name}（导入）`,
    data: payload.data,
    createdAt: Date.now(),
    updatedAt: Date.now(),
  };
  await saveSlot(record);
  await refreshSlots();
  applySaveSet(payload.data);
  setNote("导入成功，已载入并重载游戏…");
  setTimeout(() => window.location.reload(), 500);
}

// ---- 左上角圆形开关：默认收起，只有点了才展开面板 ----
function initHud() {
  const toggle = document.getElementById("hud-toggle");
  const panel = document.getElementById("hud-panel");
  const close = document.getElementById("hud-close");
  if (!toggle || !panel) return;

  const setOpen = (open) => {
    panel.hidden = !open;
    toggle.classList.toggle("open", open);
    toggle.setAttribute("aria-expanded", String(open));
    if (open) refreshSlots();
  };
  toggle.addEventListener("click", () => setOpen(panel.hidden));
  close?.addEventListener("click", () => setOpen(false));
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !panel.hidden) setOpen(false);
  });

  document.getElementById("slot-save")?.addEventListener("click", async () => {
    const data = collectSaveSet();
    if (!Object.keys(data).length) {
      setNote("当前还没有任何存档：先在游戏里存一次（Q.Save / 中断）。");
      return;
    }
    const name = `槽位 ${slotCache.length + 1}`;
    await saveSlot({ name, data, createdAt: Date.now(), updatedAt: Date.now() });
    await refreshSlots();
    setNote(`已存入「${name}」。`);
  });

  document.getElementById("slot-add")?.addEventListener("click", async () => {
    const data = collectSaveSet();
    const index = slotCache.length + 1;
    await saveSlot({
      name: `槽位 ${index}`,
      data: Object.keys(data).length ? data : {},
      createdAt: Date.now(),
      updatedAt: Date.now(),
    });
    await refreshSlots();
    setNote("已新建槽位。空白槽位可以随时被「存入当前进度」覆盖。");
  });

  document.getElementById("save-export")?.addEventListener("click", () => {
    const data = collectSaveSet();
    if (!Object.keys(data).length) {
      setNote("当前没有存档可导出。");
      return;
    }
    downloadSave("当前进度", data);
    setNote("已导出为文件。");
  });

  // 文本语言按钮:只有资源包带变体时才显示;当前版本高亮。
  const tvBlock = document.getElementById("textver-block");
  if (tvBlock) {
    // 主版在包里就是 data/TEXT.DAT(utf8 内容经 pack 替换),不带 .utf8 后缀。
    const variants = [
      ["", "data/TEXT.DAT"],
      [".gemini", "data/TEXT.DAT.utf8.gemini"],
      [".orig", "data/TEXT.DAT.utf8.orig"],
    ].filter(([, probe]) => lookup(probe) !== null);
    if (variants.length > 1) {
      tvBlock.hidden = false;
      const current = localStorage.getItem("sena.textVer") || "";
      const labels = { "": "Sakura 翻译", ".gemini": "Gemini 翻译", ".orig": "日文原文" };
      tvBlock.querySelectorAll("button[data-tv]").forEach((btn) => {
        const tv = btn.dataset.tv;
        if (!variants.some(([v]) => v === tv)) btn.hidden = true;
        if (tv === current) btn.classList.add("active");
        btn.addEventListener("click", () => {
          if (tv === (localStorage.getItem("sena.textVer") || "")) return;
          localStorage.setItem("sena.textVer", tv);
          setNote(labels[tv] ? `切换到${labels[tv]}…` : "切换中…");
          window.location.reload();
        });
      });
    }
  }

  const fileInput = document.getElementById("save-file");
  document.getElementById("save-import")?.addEventListener("click", () => fileInput?.click());
  fileInput?.addEventListener("change", async () => {
    const file = fileInput.files?.[0];
    fileInput.value = "";
    if (!file) return;
    try {
      await importSaveFile(file);
    } catch (error) {
      setNote(`导入失败：${error.message}`);
    }
  });
}

// 资源包自己声明了正确编码（game.json 的 nls）就锁定它：
// 汉化版是「cp932 字节 + 私用字形映射」或已转好的 UTF-8，选错必乱码。
function applyManifestNls(manifest) {
  const forced = new URLSearchParams(location.search).get("nls") || manifest.nls;
  if (!forced) return null;
  nlsSelect.value = forced;
  nlsSelect.disabled = true;
  const label = document.querySelector('label[for="nls"]');
  if (label) label.hidden = true;
  return forced;
}

async function showGamePicker() {
  const loadingBox = document.getElementById("loading-box");
  const picker = document.getElementById("game-picker");
  const listEl = document.getElementById("game-list");
  const titleEl = document.getElementById("overlay-title");
  if (titleEl) titleEl.textContent = "SoftPAL 游戏库";
  document.title = "SoftPAL 游戏库 · 浏览器版";
  if (loadingBox) loadingBox.hidden = true;
  if (picker) picker.hidden = false;
  const hudToggle = document.getElementById("hud-toggle");
  if (hudToggle) hudToggle.hidden = true;

  let games = [];
  try {
    const resp = await fetch("./games/index.json", { cache: "no-cache" });
    if (resp.ok) games = await resp.json();
  } catch {}
  if (!Array.isArray(games) || !games.length) {
    listEl.innerHTML = `<div class="slot-empty">还没有打包的游戏。<br>运行：<code>python3 tools/pack_game.py "&lt;游戏目录&gt;" softpal/games/&lt;游戏名&gt;</code></div>`;
    return;
  }
  listEl.innerHTML = "";
  for (const g of games) {
    const a = document.createElement("a");
    a.className = "game-card";
    a.href = `./?game=${encodeURIComponent(g.id)}`;
    const mb = g.packed ? `${(g.packed / 1048576).toFixed(1)} MB` : "";
    a.innerHTML = `
      <div>
        <div class="game-card-title">${escapeHtml(g.title || g.id)}</div>
        <div class="game-card-meta">${escapeHtml(g.id)}${mb ? ` · ${mb}` : ""}</div>
      </div>
      <span class="game-card-arrow">›</span>`;
    listEl.appendChild(a);
  }
}

async function boot() {
  if (!GAME_ID) {
    await showGamePicker();
    return;
  }
  try {
    const manifest = await loadManifest();
    assertCodecSupport(manifest);
    const nls = applyManifestNls(manifest) || nlsSelect.value;
    document.getElementById("game-title").textContent = manifest.title || "Sena Web";
    document.title = `${manifest.title || "Sena"} · 浏览器版`;

    await ensureBundle(manifest);
    installVfs();
    installSaveStore();

    setStatus("正在加载 WASM 引擎…", 76);
    await new Promise((resolve) => requestAnimationFrame(resolve));

    const module = await import("./pkg/pal_vm.js").catch(() => {
      throw new Error(
        `没有找到 ./pkg/pal_vm.js。\n` +
        `wasm 引擎是构建产物，先编译：\n  ./scripts/build-wasm.sh`
      );
    });
    globalThis.__sena = module;
    await module.default();
    setStatus("正在启动游戏…", 88);
    await new Promise((resolve) => requestAnimationFrame(resolve));

    state.rotation = initialRotation();
    fitCanvas();
    initHud();
    module.start_sena_from_directory("sena-canvas", "[]", nls);

    state.started = true;
    setStatus("进入游戏…", 96);
    setTimeout(() => {
      overlay.classList.add("hidden");
      canvas.focus();
      setTimeout(() => { overlay.style.display = "none"; }, 400);
    }, 600);
  } catch (error) {
    setStatus("启动失败", 100);
    showError(error);
  }
}

window.addEventListener("resize", () => { if (state.started) fitCanvas(); });
// 移动端地址栏收缩/展开只改 visualViewport，不触发 window.resize
window.visualViewport?.addEventListener("resize", () => { if (state.started) fitCanvas(); });

// 屏幕方向真的变了（可旋转设备）：用户没手动指定过角度，就重新按方向取默认值
window.addEventListener("orientationchange", () => {
  if (localStorage.getItem("sena.rotation") === null) {
    state.rotation = initialRotation();
    if (state.started) fitCanvas();
  }
});

nlsSelect.value = localStorage.getItem("sena.nls") || "sjis";
nlsSelect.addEventListener("change", () => {
  localStorage.setItem("sena.nls", nlsSelect.value);
  window.location.reload();
});

document.getElementById("reload").addEventListener("click", () => window.location.reload());
document.getElementById("switch-game")?.addEventListener("click", () => { window.location.href = "./"; });
document.getElementById("rotate").addEventListener("click", () => setRotation(state.rotation + 90));
document.getElementById("fullscreen").addEventListener("click", () => {
  if (document.fullscreenElement) document.exitFullscreen();
  else document.documentElement.requestFullscreen();
});
document.getElementById("dismiss-error").addEventListener("click", () => { errorPanel.hidden = true; });
document.getElementById("copy-error").addEventListener("click", () => {
  navigator.clipboard.writeText(errorText.textContent || "").catch(() => {});
});

canvas.addEventListener("click", () => canvas.focus());

// 触屏：长按 = 鼠标右键（VN 里通常是隐藏 UI / 回退）。
// 长按后必须吃掉浏览器补发的合成事件，否则会多推进一次对话。
let longPressTimer = 0;
let touchOrigin = null;
let longPressFired = false;

canvas.addEventListener("touchstart", (event) => {
  if (event.touches.length !== 1) return;
  const touch = event.touches[0];
  touchOrigin = { x: touch.clientX, y: touch.clientY };
  longPressFired = false;
  clearTimeout(longPressTimer);
  longPressTimer = setTimeout(() => {
    longPressTimer = 0;
    longPressFired = true;
    const base = {
      bubbles: true, cancelable: true, view: window,
      clientX: touchOrigin.x, clientY: touchOrigin.y,
    };
    canvas.dispatchEvent(new MouseEvent("mousemove", base));
    canvas.dispatchEvent(new MouseEvent("mousedown", { ...base, button: 2, buttons: 2 }));
    canvas.dispatchEvent(new MouseEvent("mouseup", { ...base, button: 2, buttons: 0 }));
  }, 520);
}, { passive: true });

canvas.addEventListener("touchmove", (event) => {
  if (!touchOrigin || !event.touches.length) return;
  const touch = event.touches[0];
  if (Math.hypot(touch.clientX - touchOrigin.x, touch.clientY - touchOrigin.y) > 12) {
    clearTimeout(longPressTimer);
    longPressTimer = 0;
  }
}, { passive: true });

canvas.addEventListener("touchend", (event) => {
  clearTimeout(longPressTimer);
  longPressTimer = 0;
  touchOrigin = null;
  if (longPressFired) {
    longPressFired = false;
    event.preventDefault(); // 取消随后的合成 mousedown/mouseup/click
  }
}, { passive: false });

canvas.addEventListener("contextmenu", (event) => event.preventDefault());

window.addEventListener("error", (event) => showError(event.error || event.message));
window.addEventListener("unhandledrejection", (event) => showError(event.reason));

boot();
