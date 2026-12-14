# AGENTS.md — Queens Casino 浏览器移植指南（入口）

本文件是未来 Agent 接手 `queens-casino/` 的第一入口，采用**渐进式披露**：先看本页掌握全景、命令与红线，再按需深入专题文档。

## 一句话定位
原版《Queens Casino》（v1.4.0 补丁版，~960 MB）是 **Electron + Vue 3 纯 DOM 游戏**（无原生 C++ 引擎、无 Canvas/WebGL/WASM、无加密）。本项目通过非侵入式构建流水线 + 轻量浏览器 Shim + `QPK2` 单文件资源包（`queen.xip`，**~60 MB**，含多基准 AVFP 差分 + Brotli-11 + AAC 48k），实现**零 WASM、纯浏览器原生运行**。

## 延伸文档（按需阅读）
- **架构与二进制格式**：[`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md)（`QPK2` 包结构、AVFP 差分合成、`DecompressionStream('brotli')`、`window.__queensWeb` 契约、音频/字体流水线）
- **历史踩坑与防复发清单**：[`docs/PITFALLS.md`](docs/PITFALLS.md)（修改构建、缓存、Service Worker、音频、渲染性能前**必读**）
- **用户向使用说明**：[`README.md`](README.md)

## 目录速览
```text
queens-casino/
├── tools/
│   ├── build_web.py      # 从 raw/ 或 --asar 构建可独立运行的 dist/（约 121 MB）
│   └── pack_xip.py       # 将 dist/ + 无损 raw/ 打成 QPK2 单包 dist-pak/{queen.xip,sw.js,index.html}（~60 MB）
├── web/
│   ├── shim.js           # 最先加载：electronAPI 6槽持久化、steam 成就桩、AudioContext 解锁、固定存档
│   ├── shell.js / .css   # 悬浮 HUD、Steam 存档双向迁移、竖屏横显旋转、长按右键、立绘异步解码常驻池
│   ├── server.py         # 标准库静态服务器（HTTP/HTTPS、Range 206、ETag、.br 自动命中、404 日志）
│   └── start.sh          # 一键构建检测与启动脚本
├── raw/                  # （已 .gitignore）解包原件、Steam 存档与 compress_cache/
├── dist/                 # （已 .gitignore）散文件静态版
└── dist-pak/             # （已 .gitignore）单文件 QPK2 版（queen.xip ~60 MB）
```

## 常用命令
```bash
cd queens-casino

# 1. 构建散文件版 dist/（自动复用 raw/compress_cache/，含固定 3 号槽 PC 通关存档）
python3 tools/build_web.py

# 2. 打包 QPK2 单文件版 dist-pak/（多基准 AVFP q=45/aq=70 + Brotli-11 + 去重，约 60 MB）
python3 tools/pack_xip.py

# 3. 本地 HTTPS 启动 dist-pak/（局域网手机/Firefox Service Worker 需要 HTTPS）
python3 web/server.py --dir dist-pak --port 18443 --https

# 4. 语法自检
node --check web/shim.js && node --check web/shell.js && node --check dist-pak/sw.js
python3 -m py_compile tools/build_web.py tools/pack_xip.py web/server.py
```

## 红线（修改前务必遵守）
1. **绝不提交游戏素材与个人存档**：`raw/`、`dist/`、`dist-pak/`（含 `pinned_save.js`）必须保持在 `.gitignore` 中。
2. **绝不引入 WASM / WebGL / WebGPU**：游戏本身是纯 DOM，所有解码/合成/解压均使用浏览器原生能力（`AVIF`、`OffscreenCanvas`、`createImageBitmap`、`DecompressionStream('brotli')`、`decodeAudioData`）。
3. **修改 `web/shim.js` 或 `web/shell.js` 后必须同步进 `dist/` 和 `dist-pak/`**：`queen.xip` 内嵌了 `web/*`，且 `pack_xip.py` 会将新 `queen.xip` 的 SHA-256 写入 `sw.js` 的 `PAK_VERSION` 以刷新浏览器缓存。
4. **不要对 `/assets/` 设置强缓存**：Vite 构建产物在 patch 后文件名不变，强缓存会导致浏览器用旧 JS 请求已删除的 `.png`。
5. **不修改同仓库其他子项目**（`softpal/`、`rolllog/`、`eaglercraft/`）。
