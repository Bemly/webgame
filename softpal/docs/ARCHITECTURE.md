# 运行时架构

SoftPAL（pal-vm）引擎编译成 WebAssembly，游戏资源打成纯静态分发包，**不需要任何后端接口**。

## 现在只有哪几个 wasm

只有 **一个**：`frontend/pkg/pal_vm_bg.wasm`（14.0 MB，引擎本体）。它内部用 Rust 完成了脚本 VM、
PAL 资源/封包解析、字体栅格化（`ab_glyph`）、TGA/PGD 解码、音频混音。

没有第二个 wasm，也没有 ffmpeg.wasm / harfbuzz / FreeType.wasm / Skia。其余全部是浏览器原生能力：

| 能力 | 由谁做 |
|---|---|
| AVIF / PNG / JPEG / BMP 静态图 | 浏览器原生 `createImageBitmap` → `getImageData` 拿 RGBA |
| 视频（H.264 / HEVC-in-MP4） | 原生 `<video>` 硬解，`requestVideoFrameCallback` 抓帧 |
| 画面呈现 | Rust 算好 RGBA，`CanvasRenderingContext2d.putImageData` 上屏 |
| 资源解压 | 原生 `DecompressionStream('zstd')` |
| 缓存存储 | OPFS（解压后的游戏文件）+ localStorage（存档） |

## 运行（本地预览）

```bash
./frontend/start.sh            # 默认 8123
# 或
python3 frontend/server.py 8123
```

打开 <https://localhost:8123/>。

**前置条件**：浏览器要支持 `DecompressionStream('zstd')`。当前 Zen/Firefox 需在
`about:config` 打开 `dom.compression_streams.zstd.enabled`（默认关闭）。没有这个特性时页面会
在第一次解压就报错，不会静默降级。

## 资源包格式（SPK1）

`frontend/static/game.json`（清单）+ `frontend/static/game.spk`（数据），前端用 Range 按条目取。

```
game.spk = 逐条目 zstd 帧首尾相接
entry = { p: 路径, n: 原始大小, o: 压缩帧偏移, r: 解压后偏移, c: 压缩长度, m: 0=原始/1=zstd }
```

- 压缩参数统一 `zstd -19 --zstd=wlog=23`。
  **wlog 必须 ≤ 23（8 MiB 窗口）**：Gecko 的解码器对窗口有上限，wlog=24 会直接抛
  `Frame requires too much memory for decoding`。实测把窗口从 27 压到 23 只损失约 0.05% 压缩率，
  而 `-22` 相对 `-19` 只有 0.016% 收益，所以用 `-19` 更划算。
- 压缩率低于 2% 的条目（ogg、mp4）按原始字节存（`m=0`），不白耗 CPU。
- 内容相同的条目（字体别名）共用同一段数据，`o`/`r` 相同。

## 加载流程

1. `fetch static/game.json`；版本号变了就作废旧缓存。
2. OPFS `sena-cache-v1/game.bin`：按 `o` 逐条 Range 下载 → `DecompressionStream` 流式解压
   → 按 `r` 写到大文件对应位置。`state.json` 记录已完成条目，支持断点续传。
3. 全部落盘后 `getFile()` → `URL.createObjectURL` → 引擎的同步读走
   **同步 XHR + Range**（wasm 内是阻塞调用，这是唯一可行的同步读法，单次约 0.3 ms）。
4. 第二次进入直接命中缓存，不再联网。

实测（本机、localhost）：首载 3.65 s（下载 177 MB + 解压 + 写 227 MB），二次 1.2 s。

## 体积

```
游戏原始   227.30 MB
打包后     176.96 MB   （省 22.15%）
wasm        14.0 MB   （未压缩；静态托管建议开 brotli）
```

解压后落盘 227.30 MB（OPFS）。

## 构建

引擎：

```bash
cd softpal-rs
cargo build -p pal-vm --release --target wasm32-unknown-unknown
~/.cargo/bin/wasm-bindgen --target web \
  --out-dir /tmp/pkg_new target/wasm32-unknown-unknown/release/pal_vm.wasm
cp /tmp/pkg_new/pal_vm*.{js,wasm,d.ts} ../../frontend/pkg/
```

资源包（需要 `zstd` 命令行与 `pyftsubset`）：

```bash
python3 tools/pack_game.py "<游戏目录>" frontend/static
```

打包内容：游戏目录下除隐藏目录/特典目录外的全部文件 + 虚拟文件 `dll/pal.dll`
（引擎据此判定 registered SoftPAL profile）+ `fonts/*.ttf` 字体别名。

## 部署

把整个 `frontend/` 丢给任意静态托管，**必须支持 Range（206）**。

- 不要对 `.spk` 再做一次 gzip/zstd：包内已经压过，二次压缩只会白耗 CPU。
- `game.json` 可以短缓存，`.spk` 建议长缓存 + 版本号文件名（或依赖 `game.json` 的 `version` 失效）。
- 换游戏（例如第二部）需要重新跑 `pack_game.py` 覆盖 `frontend/static/`：静态包按单部游戏构建，
  一个部署目录对应一部。

## 字体（汉化版必读）

汉化补丁的文本**不是**真 Unicode：存档里是「Shift-JIS 解码出来的码位」，由
`alyce20241129.ttf` 用私用映射画成正确字形。所以：

- 必须用游戏自带的 alyce，换成标准中文字体会把私用码位直接画成本字（就是那堆繁体怪字）。
- 打包时按 `data/TEXT.DAT` + `data/SCRIPT.SRC` 实际出现的码位切子集：
  4.42 MB → 0.58 MB，zstd 后 0.28 MB，映射关系原样保留。
- `frontend/fonts/game-jp.ttf` 只在「不带汉化补丁的原版日文」场景使用。

## 引擎侧改动（相对上游 softpal-rs）

- 视频桥：宿主 `<video>` 解码，零拷贝写 wasm 共享槽（`senaVideoWriteView` / `senaVideoFrameCommit`）。
- 图片全部走宿主：`decode_image` 在 wasm 目标下把 PNG/JPEG/BMP/AVIF 交给 `createImageBitmap`，
  wasm 内只保留 TGA/PGD 解码器（PNG/JPEG/BMP 三套 Rust 解码器只在原生构建里编译）；
  未解完返回 `ImagePending`，extcall 分发层把它转成
  `ExtCallOutcome::Retry`——恢复栈顶参数、把 pc 回卷到本指令、等一帧重跑。宿主侧
  `senaImageRequest` 用 `createImageBitmap` 异步解码，未完成返回 `null`。
- 文本底图（`load_text_base_image`）遇到 pending 时保留 dirty，下一帧重建缓存。
- 同步 VFS：`senaFileExists` / `senaFileSize` / `senaReadFile` / `senaReadRange` / `senaListDir`。

## 已知限制

- zstd 依赖浏览器特性开关，Chromium/Safari 目前跑不了。
- 存档写在 localStorage，单档上限 4.5 MB。
- 首次进入要下载 177 MB；没有做边下边玩。
- 视频依赖浏览器对 HEVC 的支持（Zen/Firefox 可以，部分平台只能软解）。

## 目录

```
webgame/
  .gitmodules                   softpal/upstream/softpal-rs → xmoezzz/softpal-rs
  .gitignore                    全仓忽略规则
  softpal/
    README.md                   模块说明
    upstream/softpal-rs/        引擎 submodule（原样，不改）
    patches/softpal-rs/         引擎补丁 0001..0005
    frontend/
      index.html main.js style.css  页面与引擎胶水
      server.py start.sh            本地静态预览（支持 Range）
      pkg/                          构建产物（忽略）
      static/                       资源包（忽略）
      fonts/game-jp.ttf             原版日文字体（汉化版用游戏自带的 alyce）
    tools/
      pack_game.py                  打资源包（zstd 逐条目 + 字体子集）
      pac_tool.py                   pac 查看/解包
    scripts/
      apply-patches.sh export-patches.sh build-wasm.sh
    docs/
      BUILD.md ARCHITECTURE.md
```

## 第二部

第二部同样是 SoftPAL，适配点在引擎里已经通用。静态化之后切换方式变为「重新打包」：

```bash
python3 tools/pack_game.py "<第二部游戏目录>" web/static
```
