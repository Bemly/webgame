// Enhanced URGE Web Runtime Glue for BLACK SOULS prototype
// Based on Admenri/urge app/urge-helper.js (MIT License) with:
// - Per-segment encodeURIComponent URL encoding (safe for &, #, %, CJK)
// - Media-priority extensionless bare resolution (.webp/.png/.opus/.ogg > .txt)
// - IndexedDB save persistence (FS.close/unlink/rename hook + preRun restore)
// - AudioContext autoplay unlock on first user gesture
// - Lazy-load transfer telemetry (window.urgeStats)

"use strict";

(function () {
  // ---- AudioContext Autoplay Unlock ----------------------------------------
  const trackedAudioContexts = new Set();
  const NativeAudioContext = window.AudioContext || window.webkitAudioContext;
  if (typeof NativeAudioContext === "function") {
    const WrappedAudioContext = function (...args) {
      const ctx = new NativeAudioContext(...args);
      trackedAudioContexts.add(ctx);
      return ctx;
    };
    WrappedAudioContext.prototype = NativeAudioContext.prototype;
    Object.setPrototypeOf(WrappedAudioContext, NativeAudioContext);
    window.AudioContext = WrappedAudioContext;
    if (window.webkitAudioContext) {
      window.webkitAudioContext = WrappedAudioContext;
    }

    const unlockAudio = () => {
      for (const ctx of trackedAudioContexts) {
        if (ctx && ctx.state === "suspended") {
          ctx.resume().catch(() => {});
        }
      }
    };
    window.addEventListener("pointerdown", unlockAudio, { capture: true, passive: true });
    window.addEventListener("keydown", unlockAudio, { capture: true, passive: true });
    window.addEventListener("touchend", unlockAudio, { capture: true, passive: true });
  }

  // ---- Asset Manifest Index ------------------------------------------------
  const mapping =
    typeof asyncMappingData === "undefined" ? null : asyncMappingData;

  const assetBase = "assets/";
  const exact = new Map();
  const bare = new Map();
  const dirs = new Map();
  const cached = new Set();
  const downloads = new Map();
  const wasmDownload = Symbol("Game.wasm");
  let wasmURL = "";

  const stats = {
    fetchedFiles: 0,
    fetchedBytes: 0,
    preloadedFiles: 0,
    missingAssets: [],
    savedFiles: [],
    idbRestored: [],
  };
  window.urgeStats = stats;

  // Higher priority wins when two files share the same stem (e.g. .webp/.png vs .txt)
  const EXT_PRIORITY = {
    ".webp": 100,
    ".png": 95,
    ".jpg": 90,
    ".jpeg": 90,
    ".bmp": 80,
    ".gif": 75,
    ".opus": 100,
    ".ogg": 95,
    ".mp3": 90,
    ".wav": 85,
    ".flac": 80,
    ".m4a": 75,
    ".wma": 70,
    ".mid": 65,
    ".rvdata2": 90,
    ".rvdata": 85,
    ".rxdata": 85,
    ".ttf": 90,
    ".otf": 85,
    ".ttc": 80,
    ".txt": 1,
  };

  function extPriority(lowerPath) {
    const slash = lowerPath.lastIndexOf("/");
    const dot = lowerPath.lastIndexOf(".");
    if (dot <= slash) return 10;
    const ext = lowerPath.substring(dot);
    return EXT_PRIORITY[ext] ?? 50;
  }

  function index(entry) {
    const path = entry.path;
    const lower = path.toLowerCase();

    if (!exact.has(lower)) exact.set(lower, entry);

    const slash = lower.lastIndexOf("/");
    const dot = lower.lastIndexOf(".");
    if (dot > slash) {
      const stem = lower.substring(0, dot);
      const prev = bare.get(stem);
      if (!prev || extPriority(lower) > extPriority(prev.path.toLowerCase())) {
        bare.set(stem, entry);
      }
    }

    const parts = path.split("/");
    let parent = "";
    for (const part of parts) {
      const bucketKey = parent.toLowerCase();
      let bucket = dirs.get(bucketKey);
      if (!bucket) {
        bucket = new Map();
        dirs.set(bucketKey, bucket);
      }
      bucket.set(part.toLowerCase(), part);
      parent = parent ? parent + "/" + part : part;
    }
  }

  if (mapping) {
    for (const key of Object.keys(mapping)) index(mapping[key]);
  }

  function normalize(path) {
    return String(path)
      .replace(/\\/g, "/")
      .split("/")
      .filter((part) => part && part.trim() !== "")
      .join("/");
  }

  function parentOf(path) {
    const slash = path.lastIndexOf("/");
    return slash < 0 ? "" : path.substring(0, slash);
  }

  function baseName(path) {
    const slash = path.lastIndexOf("/");
    return slash < 0 ? path : path.substring(slash + 1);
  }

  function resolve(path) {
    const key = normalize(path).toLowerCase();
    if (!key) return null;
    return exact.get(key) || bare.get(key) || null;
  }

  function encodeAssetUrl(relPath) {
    return assetBase + relPath.split("/").map(encodeURIComponent).join("/");
  }

  function ensureDir(path) {
    if (!path) return;
    let current = "";
    for (const part of path.split("/")) {
      if (!part) continue;
      current += "/" + part;
      try {
        FS.mkdir(current);
      } catch (error) {
        // Already exists
      }
    }
  }

  function exists(path) {
    try {
      return FS.analyzePath("/" + path).exists;
    } catch (error) {
      return false;
    }
  }

  function materialize(entry, bytes) {
    if (exists(entry.path)) return;

    const parent = parentOf(entry.path);
    ensureDir(parent);
    FS_createDataFile("/" + parent, baseName(entry.path), bytes, true, true, false);
  }

  function download(entry, done, isPreload) {
    const url = encodeAssetUrl(entry.path);
    const xhr = new XMLHttpRequest();
    xhr.responseType = "arraybuffer";

    const progress = { path: entry.path, loaded: 0, total: entry.size || 0 };
    downloads.set(entry.path, progress);
    Module.addRunDependency(url);

    let finished = false;
    const finish = (ok) => {
      if (finished) return;
      finished = true;
      downloads.delete(entry.path);
      if (!ok) cached.delete(entry.path);
      Module.removeRunDependency(url);
      done();
    };

    xhr.onprogress = function (event) {
      if (finished) return;
      progress.loaded = event.loaded;
      progress.total = event.lengthComputable ? event.total : entry.size || 0;
      showProgress();
    };

    xhr.onload = function () {
      let ok = false;
      try {
        if (xhr.status === 200 || xhr.status === 0) {
          const bytes = new Uint8Array(xhr.response);
          materialize(entry, bytes);
          stats.fetchedFiles++;
          stats.fetchedBytes += bytes.byteLength;
          if (isPreload) stats.preloadedFiles++;
          console.log("[URGE] loaded " + entry.path + " (" + bytes.byteLength + " B)");
          ok = true;
        } else {
          console.error("[URGE] " + xhr.status + " " + xhr.statusText + ": " + url);
        }
      } catch (error) {
        console.error("[URGE] failed to store " + url, error);
      }
      finish(ok);
    };

    xhr.onerror = xhr.onabort = xhr.ontimeout = function () {
      console.error("[URGE] failed to load " + url);
      finish(false);
    };

    try {
      xhr.open("GET", url);
      xhr.send();
    } catch (error) {
      console.error("[URGE] failed to request " + url, error);
      finish(false);
    }
  }

  // ---- IndexedDB Save Persistence ------------------------------------------
  // 单源托管时 /bs1/ 与 /bs2/ 共享 origin，存档库必须按游戏隔离，否则 Save01..16 互相覆盖
  const IDB_NAME = "blacksouls-urge-saves" +
    (window.URGE_GAME_SLUG ? ":" + window.URGE_GAME_SLUG : "");
  const IDB_STORE = "files";
  const IDB_VERSION = 1;
  let idbPromise = null;
  let restoringSaves = false;
  let pendingIdbWrites = new Set();

  function openSaveDB() {
    if (idbPromise) return idbPromise;
    idbPromise = new Promise((resolveDB, rejectDB) => {
      if (typeof indexedDB === "undefined") {
        resolveDB(null);
        return;
      }
      const req = indexedDB.open(IDB_NAME, IDB_VERSION);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(IDB_STORE)) {
          db.createObjectStore(IDB_STORE);
        }
      };
      req.onsuccess = () => resolveDB(req.result);
      req.onerror = () => {
        console.warn("[URGE SaveDB] open failed:", req.error);
        resolveDB(null);
      };
    });
    return idbPromise;
  }

  function isPersistablePath(fullPath) {
    if (!fullPath || typeof fullPath !== "string") return false;
    const norm = "/" + normalize(fullPath);
    if (
      norm.startsWith("/dev/") ||
      norm.startsWith("/proc/") ||
      norm.startsWith("/tmp/") ||
      norm === "/"
    ) {
      return false;
    }
    const relLower = norm.slice(1).toLowerCase();
    // Do not overwrite read-only indexed game assets
    if (exact.has(relLower)) return false;
    return true;
  }

  function idbPut(path, bytes) {
    const p = openSaveDB().then((db) => {
      if (!db) return;
      return new Promise((res, rej) => {
        const tx = db.transaction(IDB_STORE, "readwrite");
        tx.objectStore(IDB_STORE).put(new Uint8Array(bytes), path);
        tx.oncomplete = () => {
          if (!stats.savedFiles.includes(path)) stats.savedFiles.push(path);
          console.log("[URGE SaveDB] persisted " + path + " (" + bytes.byteLength + " B)");
          res();
        };
        tx.onerror = () => {
          console.error("[URGE SaveDB] write error for " + path, tx.error);
          rej(tx.error);
        };
      });
    });
    pendingIdbWrites.add(p);
    p.finally(() => pendingIdbWrites.delete(p));
    return p;
  }

  function idbDelete(path) {
    const p = openSaveDB().then((db) => {
      if (!db) return;
      return new Promise((res) => {
        const tx = db.transaction(IDB_STORE, "readwrite");
        tx.objectStore(IDB_STORE).delete(path);
        tx.oncomplete = () => {
          console.log("[URGE SaveDB] deleted " + path);
          res();
        };
        tx.onerror = () => res();
      });
    });
    pendingIdbWrites.add(p);
    p.finally(() => pendingIdbWrites.delete(p));
    return p;
  }

  function idbGetAll() {
    return openSaveDB().then((db) => {
      if (!db) return [];
      return new Promise((res) => {
        const items = [];
        const tx = db.transaction(IDB_STORE, "readonly");
        const store = tx.objectStore(IDB_STORE);
        const req = store.openCursor();
        req.onsuccess = (ev) => {
          const cursor = ev.target.result;
          if (cursor) {
            items.push({ path: cursor.key, bytes: cursor.value });
            cursor.continue();
          } else {
            res(items);
          }
        };
        req.onerror = () => res(items);
      });
    });
  }

  function installSaveHooks() {
    if (typeof FS === "undefined" || FS._urgeSaveHooked) return;
    FS._urgeSaveHooked = true;

    const origClose = FS.close.bind(FS);
    FS.close = function (stream) {
      const path = stream && stream.path;
      const writable = stream && ((stream.flags & 3) !== 0);
      const res = origClose(stream);
      if (!restoringSaves && writable && isPersistablePath(path)) {
        try {
          const norm = "/" + normalize(path);
          const data = FS.readFile(norm);
          idbPut(norm, data);
        } catch (err) {
          console.warn("[URGE SaveDB] could not read closed file " + path, err);
        }
      }
      return res;
    };

    const origUnlink = FS.unlink.bind(FS);
    FS.unlink = function (path) {
      const res = origUnlink(path);
      if (!restoringSaves && isPersistablePath(path)) {
        idbDelete("/" + normalize(path));
      }
      return res;
    };

    const origRename = FS.rename.bind(FS);
    FS.rename = function (oldPath, newPath) {
      const res = origRename(oldPath, newPath);
      if (!restoringSaves) {
        if (isPersistablePath(oldPath)) idbDelete("/" + normalize(oldPath));
        if (isPersistablePath(newPath)) {
          try {
            const norm = "/" + normalize(newPath);
            idbPut(norm, FS.readFile(norm));
          } catch (err) {
            console.warn("[URGE SaveDB] rename persist failed:", err);
          }
        }
      }
      return res;
    };
  }

  function restoreSavesPreRun() {
    installSaveHooks();
    Module.addRunDependency("urge-idb-saves");
    idbGetAll()
      .then((items) => {
        restoringSaves = true;
        try {
          for (const item of items) {
            const rel = normalize(item.path);
            if (!rel) continue;
            const parent = parentOf(rel);
            ensureDir(parent);
            const bytes = item.bytes instanceof Uint8Array
              ? item.bytes
              : new Uint8Array(item.bytes);
            FS.writeFile("/" + rel, bytes);
            stats.idbRestored.push("/" + rel);
            console.log("[URGE SaveDB] restored /" + rel + " (" + bytes.byteLength + " B)");
          }
        } finally {
          restoringSaves = false;
        }
      })
      .catch((err) => console.warn("[URGE SaveDB] restore error:", err))
      .finally(() => {
        Module.removeRunDependency("urge-idb-saves");
      });
  }

  window.urgeSaves = {
    async list() {
      const items = await idbGetAll();
      return items.map((x) => ({ path: x.path, size: x.bytes.byteLength }));
    },
    async flush() {
      await Promise.all(Array.from(pendingIdbWrites));
    },
    async exportFile(path) {
      const items = await idbGetAll();
      const found = items.find((x) => x.path === path);
      if (!found) return null;
      return new Blob([found.bytes], { type: "application/octet-stream" });
    },
    async importFile(filename, arrayBuffer) {
      const norm = "/" + normalize(filename);
      const bytes = new Uint8Array(arrayBuffer);
      await idbPut(norm, bytes);
      if (typeof FS !== "undefined") {
        restoringSaves = true;
        try {
          ensureDir(parentOf(norm.slice(1)));
          FS.writeFile(norm, bytes);
        } finally {
          restoringSaves = false;
        }
      }
      return norm;
    },
    async clearAll() {
      const db = await openSaveDB();
      if (!db) return;
      await new Promise((res) => {
        const tx = db.transaction(IDB_STORE, "readwrite");
        tx.objectStore(IDB_STORE).clear();
        tx.oncomplete = () => res();
        tx.onerror = () => res();
      });
    },
  };

  // ---- Engine Bridge -------------------------------------------------------
  window.resolveAsyncPath = function (path) {
    const entry = resolve(path);
    return entry ? entry.path : null;
  };

  window.isAsyncFileCached = function (path) {
    if (!mapping) return true;
    const entry = resolve(path);
    if (!entry) return true;
    return cached.has(entry.path) || exists(entry.path);
  };

  window.fetchLazyAsset = function (path, complete) {
    const done = complete || function () {};
    const entry = resolve(path);
    if (!entry) {
      const norm = normalize(path);
      if (!stats.missingAssets.includes(norm)) stats.missingAssets.push(norm);
      console.log("[URGE] missing asset: " + norm);
      return done();
    }
    if (cached.has(entry.path) || exists(entry.path)) {
      cached.add(entry.path);
      return done();
    }
    cached.add(entry.path);
    download(entry, done, false);
  };

  window.listAsyncDir = function (path) {
    const bucket = dirs.get(normalize(path).toLowerCase());
    return bucket ? Array.from(bucket.values()) : null;
  };

  function resourcePreload() {
    if (mapping) {
      for (const key of Object.keys(mapping)) {
        const entry = mapping[key];
        if (!entry.preload) continue;
        if (cached.has(entry.path) || exists(entry.path)) continue;

        cached.add(entry.path);
        download(entry, function () {}, true);
      }
    }
    showProgress();
  }

  // ---- Progress UI ---------------------------------------------------------
  const spinnerElement = document.getElementById("spinner");
  const statusElement = document.getElementById("status");
  let dependenciesLeft = 0;
  let runtimeStatus = "";

  function formatBytes(bytes) {
    const units = ["B", "KiB", "MiB", "GiB", "TiB"];
    let unit = 0;
    while (bytes >= 1024 && unit < units.length - 1) {
      bytes /= 1024;
      ++unit;
    }
    return bytes.toFixed(unit ? 1 : 0) + " " + units[unit];
  }

  function formatDownload(loaded, total) {
    if (!(total > 0)) return formatBytes(loaded) + " downloaded";
    const percent = Math.min(100, (loaded / total) * 100).toFixed(1);
    return percent + "% (" + formatBytes(loaded) + " / " + formatBytes(total) + ")";
  }

  function showProgress() {
    if (!spinnerElement || !statusElement) return;
    let text = runtimeStatus;
    if (downloads.size) {
      text =
        "Downloading...\n" +
        Array.from(downloads.values(), (progress) =>
          progress.path + ": " + formatDownload(progress.loaded, progress.total)
        ).join("\n");
    } else if (!text && dependenciesLeft) {
      text =
        "Preparing... (" +
        (Module.totalDependencies - dependenciesLeft) +
        "/" +
        Module.totalDependencies +
        ")";
    }
    statusElement.textContent = text;
    spinnerElement.hidden = !text;
    statusElement.hidden = !text;
  }

  async function fetchWasm(browserFetch, receiver, input, init) {
    const progress = { path: "Game.wasm", loaded: 0, total: 0 };
    downloads.set(wasmDownload, progress);
    showProgress();

    const finish = () => {
      if (downloads.get(wasmDownload) !== progress) return;
      downloads.delete(wasmDownload);
      showProgress();
    };

    try {
      const response = await browserFetch.call(receiver, input, init);
      if (!response.ok || !response.body || typeof ReadableStream === "undefined") {
        finish();
        return response;
      }

      const encoding = response.headers.get("Content-Encoding");
      const total = Number(response.headers.get("Content-Length"));
      if (
        (!encoding || encoding.toLowerCase() === "identity") &&
        Number.isFinite(total) &&
        total > 0
      ) {
        progress.total = total;
      }
      showProgress();

      const reader = response.body.getReader();
      const body = new ReadableStream({
        async pull(controller) {
          try {
            const { done, value } = await reader.read();
            if (done) {
              reader.releaseLock();
              finish();
              controller.close();
              return;
            }
            progress.loaded += value.byteLength;
            showProgress();
            controller.enqueue(value);
          } catch (error) {
            finish();
            controller.error(error);
          }
        },
        cancel(reason) {
          finish();
          return reader.cancel(reason);
        },
      });
      return new Response(body, {
        status: response.status,
        statusText: response.statusText,
        headers: response.headers,
      });
    } catch (error) {
      finish();
      throw error;
    }
  }

  const browserFetch = window.fetch;
  if (typeof browserFetch === "function") {
    window.fetch = function (input, init) {
      let url = "";
      if (wasmURL) {
        try {
          url = new URL((input && input.url) || input, document.baseURI).href;
        } catch (error) {
          // ignore
        }
      }
      if (url !== wasmURL || !wasmURL) {
        return browserFetch.call(this, input, init);
      }
      return fetchWasm(browserFetch, this, input, init);
    };
  }

  window.Module = {
    locateFile(path, prefix) {
      const url = prefix + path;
      if (path === "Game.wasm") wasmURL = new URL(url, document.baseURI).href;
      return url;
    },
    canvas: document.getElementById("canvas"),
    preRun: [restoreSavesPreRun, resourcePreload],
    totalDependencies: 0,
    print(...args) {
      console.log(...args);
    },
    printErr(...args) {
      console.error(...args);
    },
    setStatus(text) {
      if (text) console.log(text);
      const progress =
        text && text.match(/^(Downloading.*?)\s*\((\d+(?:\.\d+)?)\/(\d+)\)$/);
      runtimeStatus = progress
        ? progress[1] + " " + formatDownload(Number(progress[2]), Number(progress[3]))
        : text || "";
      showProgress();
    },
    monitorRunDependencies(left) {
      dependenciesLeft = left;
      window.Module.totalDependencies = Math.max(
        window.Module.totalDependencies,
        left
      );
      showProgress();
    },
  };
})();
