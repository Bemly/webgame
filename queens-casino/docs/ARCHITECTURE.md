# Queens Casino 浏览器移植架构说明

> 本文档面向需要修改构建流水线、`QPK2` 资源包、Service Worker 或浏览器适配层的开发者与 Agent。遇到具体报错或性能问题请先查 [`PITFALLS.md`](PITFALLS.md)。

## 1. 为什么不需要 WASM
- 原版游戏基于 Electron 25（`electron-vite`）打包，前端是 **Vue 3.3.4 + Vuex 4.1.0 + GSAP 3.12.4 + Axios 1.6.2** 的纯 DOM 应用，不含 Canvas/WebGL/原生 C++ 引擎，JS/CSS 未混淆且未加密。
- 渲染进程对 Electron/Steam 的全部外部依赖极窄（仅 6 处）：
  1. `window.electronAPI`（5 处）：`saveFile(slot, isAuto, content)`、`listSaves()`、`readSave(slot, isAuto)`，仅用于 6 个存档槽（`save1-3.json` / `autosave1-3.json`）。活跃存档 `queens_savedata2` 与音量原本就在 `localStorage`。
  2. `window.steam.activateAchievement(name)`（1 处，已有可选链守卫）。
  3. 0 次调用 `require`、`fs`、`ipcRenderer`、`process`。

## 2. 两阶段构建流水线

### 阶段 A：`tools/build_web.py` → `dist/`（~121 MB，散文件可独立运行）
1. **清理与剪枝**：跳过 OS 垃圾文件（`desktop.ini` / `.DS_Store`）及确认 0 引用的 6 个废弃文件（`sounds/bgm/chara5_2.mp3` 5 MB、`sounds/se/scene_208.mp3`、`images/queens/ogp.png`、`etc/senden.png`、`etc/title_thin.png`、`backgrounds/title_43.png`）。
2. **路径修复**：将 `index-*.js` 中 2 处硬编码根绝对路径（`/images/queens/suits/suit_{h,s}_l.png`）改为相对路径。
3. **跨浏览器音频**：
   - SE：全部 `.ogg`（47 个）转 `.mp3`，所有 8-bit PCM `.wav`（`critical.wav`、`firewall.wav`、`touch_2.wav`）升级为 16-bit `pcm_s16le`，并改写 `sounds.se` 清单。
   - BGM：29 首 BGM 用 `ffmpeg`（macOS 优先 `aac_at`，其他平台 `aac`）编码为 `48k` `.m4a`（`+faststart`），改写 `sounds.bgm` 清单 `mp3` → `m4a`。
4. **图片与字体**：PNG 转 AVIF（带 `raw/compress_cache/avif/` 落盘缓存；纯不透明图自动剥离 alpha）；`fontTools.subset` 按 JS/CSS/HTML 实际出现的字符集裁剪 4 个大字体（`SourceHanSansSC/TC`、`MPLUSRounded1c`、`SourceSerif4`）。
5. **固定存档（可选）**：若存在 `raw/save/save3.json`，生成 `dist/web/pinned_save.js` 注入在 `shim.js` 之前，实现零异步竞态的只读固定槽位。

### 阶段 B：`tools/pack_xip.py` → `dist-pak/`（~60 MB，单文件 `QPK2`）
输出仅 3 个文件：`queen.xip`（~60 MB）、`sw.js`、`index.html`。

#### `QPK2` 二进制格式
```text
Offset 0..4   : b"QPK2"
Offset 4..8   : uint32 LE  index_br_len（Brotli -q 11 压缩后的索引长度，约 20 KB）
Offset 8..12  : uint32 LE  file_count（1,970）
Offset 12..16 : uint32 LE  flags（bit 0 = 1 表示索引为 Brotli 流）
Offset 16..   : index_br（UTF-8 JSON: {"v": 2, "files": {...}}）
Payload       : 去重后的连续数据块（SHA-256 相同内容共享同一段 [offset, length]）
```

索引条目编码：
- `[offset, length, mime, 0]`：**原始数据**（AVIF 整图、M4A/MP3/WAV、GIF）。
- `[offset, length, mime, 2]`：**Brotli -q 11 流**（JS、CSS、字体、pinned_save 等），`sw.js` 用浏览器原生 `new DecompressionStream('brotli')` 解压。
- `[offset, length, "image/avif", 3, basePath, x, y, w, h]`：**多基准 AVFP 矩形差分补丁**（直接从无损 `raw/` PNG 裁剪变化矩形并以 `q=45, aq=70, speed=4` 编码，避免二次有损；基准链深度恒为 1，无递归；0 像素差异直接做成 0 字节别名）。

#### `sw.js` 运行时合成与缓存策略
- 启动时发两次 `Range` 请求读 16B 包头与 ~20 KB `index.br`，`DecompressionStream('brotli')` 解出内存索引。
- `PAK_VERSION`（`queen.xip` SHA-256 前 12 位）硬编码进 `sw.js` 并作为 `?v=` 查询参数附加到默认 Range 请求，保证每次重建自动更新 SW 并避免 Range 缓存污染。
- **AVFP 合成链路**：
  1. 先查 `caches.open('qc-avfp-' + PAK_VERSION)`，命中直接 `< 1 ms` 返回。
  2. 未命中时，通过 `avfpPending` 合并并发请求；通过 `baseBitmapCache`（LRU 16 张，不手动 `.close()` 避免并发引用失效）+ `baseBitmapPending` 复用已解码的基准 `ImageBitmap`。
  3. 在 `OffscreenCanvas` 上执行 `drawImage(base)` → `clearRect(x, y, w, h)` → `drawImage(patch, x, y, w, h)` → `convertToBlob({ type: 'image/webp', quality: 0.88 })`，写入 Cache API 并返回。

## 3. 浏览器运行时契约（`shim.js` ↔ `shell.js`）
- `web/shim.js` 必须同步加载于游戏 ES module 之前，暴露 `window.electronAPI`、`window.steam`、`AudioContext` 手势自动 `resume()` 代理，以及统一管理接口 `window.__queensWeb`（`listSlots` / `getSlot` / `setSlot` / `deleteSlot` / `isPinnedSlot` / `getActiveSave` / `setActiveSave` / `exportAllBundle` / `importAllBundle` / `getAchievements` / `resumeAudio` / `getAudioState`）。
- `web/shell.js` 严格使用 `#qc-web-root` / `.qc-web-*` 隔离样式，提供：
  - 左下角悬浮条（避开右上角游戏 `.sound_manager`）：Web 工具抽屉、全屏、旋转（`0/90/180/270°` 竖屏横显，手机竖屏默认 `90°`）、音频解锁提示条。
  - 移动端 450ms 长按合成 `contextmenu`（适配游戏 15 处右键详情）。
  - `initImageDecodeOptimizer()`：自动给游戏内 `<img>` 设置 `decoding="async"`，并维护 24 张立绘/场景的 `Image()` 解码常驻池，防止 Firefox 在 hover 切换 `src` 时反复主线程同步重解 AVIF。

## 4. 体积演进记录（v1.4.0 补丁完整版）
| 阶段 | 体积 | 核心手段 |
|---|---:|---|
| 原版解包 `out/renderer/` | `959.8 MB` | 1,735 张 PNG（865 MB）+ 100 MB 音频 + 37 MB 字体 |
| `dist/` 第一版（AVIF q55 + MP3） | `144.5 MB` | PNG→AVIF q55/aq80/s4、MP3 重压、字体裁子集 |
| `dist-pak/queen.xip`（QPK2） | **`59.94 MB`** | 多基准 AVFP 差分（q45/aq70）+ BGM `aac_at 48k` M4A + 删 6 个废文件 + Brotli-11 + 去重 |
