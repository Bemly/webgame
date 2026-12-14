# Queens Casino — 浏览器移植版

将 Steam PC 版《Queens Casino》移植为纯静态 Web 应用，无需后端服务器，可在桌面与移动端现代浏览器中直接运行，并支持与 Steam Windows 原版存档双向互通。

> 仓库仅包含构建脚本、浏览器运行时 Shim、壳层 HUD 与静态服务代码；原始游戏解包文件（`raw/`）与构建产物（`dist/`、`dist-pak/`）不入库。
> 进阶开发与排错文档（渐进式披露）：[AGENTS.md](AGENTS.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/PITFALLS.md](docs/PITFALLS.md)

## 架构概览（为何无需 WASM）

经源码级审计，原版客户端基于 Electron（`electron-vite`）打包，渲染进程本身是纯前端 DOM 游戏（**Vue 3 + Vuex 4 + GSAP + Axios**），不含 Canvas/WebGL/原生 C++ 游戏引擎，也无自定义加密资源。

渲染进程对 Electron / Steam 的外部依赖极窄，仅有两处：
1. `window.electronAPI`（5 处调用）：用于 6 个存档槽（`save1-3.json`、`autosave1-3.json`）的本地文件读写；活跃存档 `queens_savedata2` 与音量设置原本就存储在 `localStorage`。
2. `window.steam.activateAchievement`（1 处调用）：触发 Steam 成就解锁。

因此无需重写或编译 WASM，只需：
- **构建期资源流水线（`tools/build_web.py`）**：修补 2 处硬编码绝对图片路径，将 Safari/iOS 不支持的 `.ogg` 及 8-bit `.wav` 音效转码为通用 `.mp3` / 16-bit `.wav`，更新 CSP 并注入 Web 运行时脚本。
- **浏览器运行时 Shim（`web/shim.js`）**：先于游戏入口加载，用 `localStorage` 实现 `window.electronAPI` 6 槽持久化、接管 `window.steam.activateAchievement`，并在首次用户手势时自动 `resume()` `AudioContext` 解决浏览器自动播放限制。
- **壳层 HUD 与适配层（`web/shell.js` + `web/shell.css`）**：提供左下角可折叠工具栏（避开右上角游戏原生音量按钮），支持存档导入/导出、全量备份、成就提示、全屏切换、小屏等比缩放与触屏长按右键。

## 目录结构

```text
queens-casino/
├── tools/
│   └── build_web.py       # 资源提取、路径修补、音频转码与 dist/ 生成
│   └── pack_xip.py        # 将 dist/ 打成单个 queen.xip + Service Worker 加载壳（dist-pak/）
├── web/
│   ├── shim.js            # Electron/Steam 兼容层与 AudioContext 手势解锁
│   ├── shell.js           # 悬浮 HUD、存档管理、视口缩放与长按右键适配
│   ├── shell.css          # 壳层独立样式（全部 qc-web- 前缀）
│   ├── server.py          # Python 标准库静态服务器（MIME、缓存、局域网）
│   └── start.sh           # 一键构建检测与启动脚本
├── raw/                   # （不入库）解包后的原始游戏文件与示例存档
└── dist/                  # （不入库）构建生成的纯静态可部署目录
```

## 构建 `dist/`

### 前置依赖
- Python 3.10+
- `ffmpeg`（用于将 `.ogg` 音效转为 `.mp3`、8-bit `.wav` 转为 16-bit PCM）

### 构建命令

方式 A — 已将原版解包至 `raw/app_unpacked/out/renderer/` 时直接运行：

```bash
cd queens-casino
python3 tools/build_web.py
```

方式 B — 直接从任意 Steam 安装目录的 `app.asar` 解包并构建：

```bash
cd queens-casino
python3 tools/build_web.py --asar "<Steam路径>/Queens Casino/resources/app.asar"
```

构建完成后会在 `queens-casino/dist/` 生成完整的纯静态站点（默认启用对齐 `softpal` 的资源压缩流水线：1,735 张 PNG → AVIF `q=55/aq=80/speed=4`、MP3 重压、字体按游戏字符裁剪、`brotli -q 11` 预压；v1.4.0 补丁完整版可从约 960 MB 压缩至约 **144.5 MB**，并带 `raw/compress_cache/` 落盘缓存），可直接由本地脚本启动或部署至任意静态文件托管服务。如需关闭压缩可加 `--no-compress`。

### 单文件资源包打包（`queen.xip`，零膨胀 Range 按需加载）
如需把近 2,000 个零散静态文件合并成**单个资源包 `queen.xip`（约 141 MB）** + 极简 `index.html` / `sw.js`（通过 Service Worker + HTTP `Range` 按需分段读取，支持 `?pak=<自定义URL>`）：

```bash
cd queens-casino
python3 tools/pack_xip.py                 # 输出 dist-pak/{index.html, sw.js, queen.xip}
python3 web/server.py --dir dist-pak --port 8080
```

### 固定内置 PC 存档槽位（可选）
构建时若存在 `raw/save/save3.json`，默认会将其以只读形式内嵌为 `dist/web/pinned_save.js` 并固定到 **手动存档 3 (`save3.json`)**（不可被误覆盖或删除，任何浏览器/无痕模式下打开即可直接在游戏内或「Web 工具」中加载）：

```bash
# 指定其他存档文件或槽位
python3 tools/build_web.py --pinned-save raw/save/save3.json --pinned-slot save3.json --pinned-label "PC通关存档"

# 禁用固定存档
python3 tools/build_web.py --no-pinned-save
```

## 本地与局域网启动

```bash
cd queens-casino
./web/start.sh                  # 默认监听 0.0.0.0:8080（若无 dist/ 自动构建）
./web/start.sh 9000             # 指定端口
```

或直接调用 `server.py`：

```bash
python3 web/server.py --host 0.0.0.0 --port 8080 --dir dist
```

启动后终端会同时打印本机与局域网访问地址，例如：
- 本机：`http://localhost:8080/`
- 局域网手机/平板：`http://<本机局域网IP>:8080/`

### 桌面端与移动端说明
- **桌面端（视口 ≥ 1200×540）**：不做任何缩放变形，保持 100% 原生像素与鼠标坐标；首次点击任意位置自动解锁音频（若浏览器暂停了音频，左下角也会出现一键开启声音按钮）。
- **窄屏 / 移动端（视口 < 1200×540）**：自动对游戏画面居中自适应缩放；**长按屏幕约 0.45 秒**即可模拟右键，查看卡牌、技能、Buff 与姿态详情。

## 与 Steam Windows 版双向迁移存档

Steam Windows 版存档通常位于游戏安装目录下的 `save/` 文件夹，包含 `save1.json`～`save3.json` 与 `autosave1.json`～`autosave3.json`。

### Steam PC → 浏览器
1. 点击页面左下角 **「Web 工具」** 打开侧边抽屉，进入 **「存档管理」**。
2. 选择以下任一方式导入 PC 端的 `save/*.json`：
   - **直接覆盖当前活跃存档**：点击顶部 `queens_savedata2` 卡片的 **「导入 Steam JSON 覆盖」**，确认后点击 **「立即刷新页面」** 即可直接进入该进度。
   - **导入到 6 个存档槽位**：点击对应槽位（`save1-3.json` / `autosave1-3.json`）的 **「导入 JSON」**，随后可在游戏内置的「存档管理」界面自由读取。

### 浏览器 → Steam PC
1. 打开 **「Web 工具」→「存档管理」**。
2. 点击任意已保存槽位（或当前活跃存档）的 **「导出」**，即可下载标准格式的 `save1.json`～`save3.json` / `autosave1.json`～`autosave3.json`。
3. 将导出的 `.json` 文件直接放回 Steam 游戏目录的 `save/` 文件夹即可无缝读取。

### 浏览器跨设备备份
使用 **「存档管理」** 底部的 **「导出全量备份」/「导入全量备份」**，可一次性打包或还原活跃存档、全部 6 个槽位、已解锁成就及音量设置。
