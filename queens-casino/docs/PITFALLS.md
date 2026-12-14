# Queens Casino 移植踩坑与解决方案（防复发手册）

> 记录本项目从 Electron 拆包、压缩到浏览器实测全过程中**真实踩过的每一个坑**。后续 Agent 修改相关模块前请先核对对应条目。

---

## 一、原版游戏与浏览器兼容性坑

### 1. 全局无声：`AudioContext` 创建后从未 `.resume()`
- **现象**：打开游戏后 BGM/SE 完全无声，控制台无报错。
- **根因**：`GlobalSoundManager.mounted()` 在无用户手势时直接 `new AudioContext()`，Electron 下默认 `running`，但普通浏览器下处于 `suspended`，且原代码从未调用 `.resume()`。
- **解决**：`web/shim.js` 用 `Proxy` 包装 `AudioContext`/`webkitAudioContext`，在首次 `pointerdown`/`touchstart`/`mousedown`/`keydown`/`click`（`capture: true`）自动 `.resume()`。

### 2. Safari / iOS 音效解码失败（Ogg Vorbis & 8-bit WAV）
- **现象**：WebKit 下大量 SE 音效 `decodeAudioData` 失败。
- **根因**：原版 SE 含 46 个 `.ogg`（Vorbis）及 3 个 8-bit PCM `.wav`（`critical.wav`、`firewall.wav`、`touch_2.wav`）。
- **解决**：`build_web.py` 用 `ffmpeg` 将所有 `.ogg` 转为 `.mp3`（并改写 `sounds.se` 清单），同时用 `wave.open().getsampwidth() < 2` 自动探测所有 8-bit WAV 原位升为 16-bit `pcm_s16le`（不要硬编码文件名列表，补丁版新增了 `touch_2.wav`）。

### 3. 子路径部署 2 张花色图 404
- **现象**：部署在非根路径时 `suit_h_l.png` / `suit_s_l.png` 404。
- **根因**：游戏 JS 里有 2 处硬编码了根绝对路径 `/images/queens/suits/suit_{h,s}_l.png`。
- **解决**：`build_web.py` 构建期精准替换为相对路径并断言替换次数为 2。

---

## 二、构建脚本与资源压缩坑

### 4. JS 模板字符串 `.png` → `.avif` 正则漏改
- **现象**：构建报错 `Unrewritten local .png references: ['}.png']`。
- **根因**：JS 中大量动态路径形如 `` `scenes/scene${scene.id}_1.png` ``，按前缀关键字匹配的正则漏掉了紧跟 `}` 的 `.png`。
- **解决**：改为匹配 `r'(https?://[^\s"\'`]*?\.png)|\.png\b'`——仅保留 `http(s)://` 外链（如 `https://vuejs.org/.../favicon-96x96.png`），其余所有 `.png` 一律改 `.avif`。

### 5. `/assets/` 强缓存导致压缩后大面积 `.png` 404（且旧画面看似正常）
- **现象**：把 PNG 换成 AVIF 重建后，标题/主菜单看似正常，但点开未访问过的角色/记录页时大量请求 `.png` 报 404。
- **根因**：`assets/index-c82ac774.js` 内容被 patch 改成了 `.avif`，但文件名没变；`server.py` 原本给 `/assets/` 设了 `max-age=86400`，导致浏览器继续执行旧 JS，访问过的 `.png` 命中磁盘缓存蒙混过关，没访问过的直接 404。
- **解决**：`server.py` 对 `/assets/`（JS/CSS）改用 `Cache-Control: no-cache`（配合 ETag 304 校验）。

### 6. `aac_at` 的 HE-AAC profile 参数报错
- **现象**：`ffmpeg -c:a aac_at -profile:a aac_he` 报 `Undefined constant`。
- **根因**：macOS `aac_at` 不识别字符串 `aac_he`，且标准 `aac_at -b:a 48k -movflags +faststart` 在 100% 浏览器（Firefox/Chrome/Safari）兼容性最好且体积已降到 43%。
- **解决**：BGM 统一用 `aac_at -b:a 48k`（非 macOS 回退 `aac`），同步改写 `sounds.bgm` 清单 `mp3` → `m4a`，`server.py` 补齐 `.m4a: audio/mp4`。

### 7. 跨机并行 AVIF 编码环境坑
- **macOS Python 3.15**：`ProcessPoolExecutor` 默认 `spawn`，不能在 `python3 - << 'EOF'`（`<stdin>`）里开进程池，必须把脚本写成磁盘 `.py` 文件。
- **Windows 绿色环境**：免安装方案直接下载 `python-3.13.x-embed-amd64.zip` 取消 `._pth` 中 `#import site` 注释，再直接从清华镜像下载 `pillow-*-cp313-win_amd64.whl` 解压到 `Lib\site-packages`（无需 `pip`、不写注册表）。
- **国内 PyPI 网络**：Linux/fnOS 装 `pillow` 需加 `-i https://pypi.tuna.tsinghua.edu.cn/simple`。

---

## 三、`QPK2`（`queen.xip`）与 Service Worker 坑

### 8. 异步 SW 挂载后页面空白（Vue 未渲染）
- **现象**：左下角 Web 工具栏正常出现，但游戏主画面空无一物（`#window` 为空）。
- **根因**：原游戏入口末尾用 `document.addEventListener("DOMContentLoaded", () => app.mount("#window"))` 挂载 Vue；`dist-pak/index.html` 等 `await navigator.serviceWorker.ready` 完成后才动态插入游戏脚本，此时 `DOMContentLoaded` 早已触发过。
- **解决**：`index.html` 在 `await loadScript(gameJs, true)` 之后，若 `document.readyState !== 'loading'` 且 `#window` 无子节点，主动 `document.dispatchEvent(new Event('DOMContentLoaded', { bubbles: true }))`。

### 9. 重建 `queen.xip` 后 SW 索引与 Range 缓存错位
- **现象**：更新 `queen.xip` 后页面资源乱码或加载失败。
- **根因**：`sw.js` 内容未变导致旧 SW 不更新、继续拿内存里的旧 `indexMap` 偏移去读新 `queen.xip`；且浏览器 HTTP Range 缓存可能混用新旧包体的字节段。
- **解决**：`pack_xip.py` 将 `queen.xip` 的 SHA-256 前 12 位注入 `sw.js` 作为 `PAK_VERSION`，Range 请求自动带 `?v=${PAK_VERSION}`，并在 SW `activate` 时清理旧版本 `qc-avfp-*` 缓存。

### 10. 强制刷新（`Cmd/Ctrl+Shift+R`）绕过 Service Worker 导致全页 404
- **现象**：用户强刷页面时 `navigator.serviceWorker.controller === null`，若退回用 `reg.active` 放行加载，所有 `./assets/*` 绕过 SW 直接 404。
- **解决**：`index.html` 检测到 `controller === null` 时用 `location.replace(location.href)` 做一次普通导航（配 `sessionStorage` 标志防死循环）。

### 11. `sw.js` 并发 AVFP 合成时提前 `.close()` 底图导致裂图
- **现象**：回想/记录界面并发加载 15+ 张不同立绘时，可能触发 `InvalidStateError: ImageBitmap is closed`。
- **根因**：LRU 缓存淘汰旧 `baseBmp` 时同步调用了 `oldestBmp.close()`，而另一条正在 `await fetchRange(patch)` 的协程还持有该引用。
- **解决**：LRU 淘汰只做 `Map.delete()` 交给 GC 回收；并用 `baseBitmapPending` + `avfpPending` 合并并发重复请求。

### 12. 首次打开 `favicon.png` 抢跑 404 & 浏览器兼容性
- **解决**：`<link rel="icon">` 初始设为 `data:,`，等 SW 接管后再改为 `./favicon.png`。
- **注意**：`QPK2` 使用原生 `DecompressionStream('brotli')`，目前仅 Firefox / Zen 等 Gecko 浏览器原生支持；Chrome/Safari 会在启动页收到明确提示（散文件版 `dist/` 全浏览器通用）。

---

## 四、渲染性能坑（Zen / Firefox Profiler 实测定位）

### 13. 首页划过角色卡片“一顿一顿卡”（LongTask 619 ms）
- **Profiler 证据**：
  1. `sw.js` 未缓存 AVFP 合成结果，每次 hover `character5_5.avif` 都重跑一次 `1024×2048` `OffscreenCanvas` + `convertToBlob('image/webp', 0.96)`（单次 `400–1355 ms`，同一张图被重复算 3–4 次）。
  2. Firefox 在 Vue 切换 `<img src>` 时会释放旧 `character*_1.avif` 解码位图，鼠标移出切回时在主线程 `ViewManagerFlush` (`Image Paint`) 同步重解 `1024×2048` AVIF（单帧 `150–237 ms`，累计 `3,503 ms`）。
- **解决**：
  1. `sw.js` 接入 **Cache API（`qc-avfp-${PAK_VERSION}`）** 持久化缓存每张已合成的 AVFP 结果，同时 WebP 编码质量调为 `0.88` 提速，二次命中 `< 1 ms`。
  2. `shell.js` 新增 `initImageDecodeOptimizer()`：通过 `MutationObserver` 给游戏内所有 `<img>` 强制加 `decoding="async"`，并维护一个 24 张立绘/场景的 `Image()` + `.decode()` LRU 常驻池。
  3. **核心根因（Gecko 实测调用栈证实）**：原游戏首页菜单卡片 CSS（`index-de230607.css:4249-4254`）写了 `.container[data-v-a269499a] { transition: flex 0.1s; }` 和 `:hover { flex: 1.2; }`。鼠标每次划过任意一张卡片，同一 `flex` 行里的 **全部 8 张立绘卡片** 的布局宽度 `width: 100%` 会在每一动画帧同时变化；在 Firefox/Gecko 中，`<img>` 布局宽度一旦变化，`will-change: transform` 无法阻止重解，`WebRender display list` 会在单帧内同步触发全部 7–8 张 `1024×2048` AVIF 的 `DecodePool::SyncRunIfPossible`（每张 45–160ms，合计 300–700ms/帧）。在 `web/shell.css` 用 `.container[data-v-a269499a] { transition: background 0.1s !important; }` + `:hover { flex: 1 !important; }` 去掉 `flex` 布局重排动画（保留蓝色光晕、`filter` 高亮、表情切换与 GPU `transform` 缩放）即可根治。

---

## 五、发布与托管坑

### 14. GitHub Release 大文件上传超时 & 跨域 CORS
- **上传**：代理环境下 `gh release upload` / `curl` 上传 140 MB 易触发 HTTP 408 / Connection reset，失败后需通过 GitHub API 删除残余 `starter` 状态附件再重试（或直接网页拖拽）；多账号机器用 `gh auth switch -u Bemly` 切换。
- **CORS**：`github.com/.../releases/download/...` 会 302 到 `objects.githubusercontent.com`（不返回 `Access-Control-Allow-Origin: *`），浏览器无法直接跨域 `fetch` Range；部署 `index.html` + `sw.js` 时需在 Cloudflare Worker / Nginx 上做同源 `/queen.xip` 反代并透传 `Range` 请求头。
