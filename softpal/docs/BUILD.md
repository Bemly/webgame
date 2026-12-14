# 构建与打包

## 0. 准备

```bash
git clone <this repo> softpal
cd softpal
git submodule update --init --recursive
```

工具链：

| 依赖 | 版本/说明 |
|---|---|
| Rust | 需要 `rustup target add wasm32-unknown-unknown` |
| `wasm-bindgen` CLI | **必须与 `upstream/softpal-rs/Cargo.lock` 里的 `wasm-bindgen` 同版本**（当前 0.2.130） |
| `binaryen` (`wasm-opt`) | release 构建后置优化与段剥离（`brew install binaryen`） |
| `brotli` / `zstd` | 打包资源默认 `brotli -q 11`（并预压 `.wasm.br`）；`--codec=zstd` 需 `zstd` 1.5+ |
| Python | 3.10+，另需 `fonttools`（`pip install fonttools`） |

`wasm-bindgen` 不在 PATH 里时用 `WASM_BINDGEN=/path/to/wasm-bindgen ./scripts/build-wasm.sh`。

## 1. 打补丁

```bash
./scripts/apply-patches.sh
```

对 submodule 依次应用 `patches/softpal-rs/0001..0020`。已应用过的会自动跳过，
想回到上游原样：`git -C upstream/softpal-rs checkout . && git -C upstream/softpal-rs clean -fd`。

## 2. 编 wasm

```bash
./scripts/build-wasm.sh
```

等价于：

```bash
cd upstream/softpal-rs
cargo build -p pal-vm --release --no-default-features --features device-audio --target wasm32-unknown-unknown
wasm-bindgen --target web --out-dir ../../frontend/pkg \
  target/wasm32-unknown-unknown/release/pal_vm.wasm
wasm-opt -Os --strip-debug --strip-producers --enable-bulk-memory \
  --enable-nontrapping-float-to-int --enable-sign-ext --enable-mutable-globals \
  ../../frontend/pkg/pal_vm_bg.wasm -o ../../frontend/pkg/pal_vm_bg.wasm
brotli -q 11 -f -o ../../frontend/pkg/pal_vm_bg.wasm.br ../../frontend/pkg/pal_vm_bg.wasm
```

产物落在 `frontend/pkg/`（`pal_vm.js`、`pal_vm_bg.wasm`、`.br`、`.d.ts`），已被 `.gitignore` 忽略。
当前 release wasm 大小约 **1.93 MiB**（未压缩），`brotli -q 11` 预压后 **638 KiB**。

## 3. 打包游戏资源

```bash
python3 tools/pack_game.py "<游戏目录路径>" [输出目录] [--pal-dll=<Pal.dll 路径>] [--title=<显示标题>]
```

- 输出目录默认 `games/<游戏目录名>/`，产出 `game.json` + `game.spk`，并自动更新 `games/index.json`。
- 自动剔除 Windows `.exe` 及除 `dll/Pal.dll` 外的 `.dll`。
- `--pal-dll` 不填时会在游戏目录里找 `_windows_only/dll/Pal.dll`、`dll/Pal.dll`；
  都没有会告警（registered 扩展与 `last_path_wins` 覆盖顺序会失效）。
- 字体：若游戏自带 `alyce*.ttf` / `sc_font.ttf`，按 `data/TEXT.DAT` + `data/SCRIPT.SRC` + `uif_config.json` 实际码位切子集，再以 `fonts/game*.ttf` 别名暴露给引擎。

当前基准（brotli `-q 11` + PAC 合并去重 + AVIF 遮罩 + HEVC 表情重编 + Ogg Opus 音频）：
- 1 号：原始 157.82 MiB → 打包 **126.36 MiB**
- 2 号：原始 180.27 MiB → 打包 **124.43 MiB**

## 4. 本地预览

```bash
./frontend/start.sh          # 默认 8123
```

打开 <https://localhost:8123/>。

首次需要证书：`./scripts/gen-cert.sh`（写入 `frontend/.certs/`，不入库）。
手机访问用 `https://<本机IP>:8123/`，自签警告选「继续访问」。

**必须**使用支持 `DecompressionStream('brotli')` 的浏览器（Firefox / Zen 原生支持；Chrome / Edge 暂不支持）。

## 5. 单文件 .xip 分发（可选）

如果需要把整部游戏（公共前端 + WASM + `game.spk`）打成零膨胀单文件 `.xip` 丢到 Release / 对象存储：

```bash
python3 tools/pack_xip.py tenmao1 --name tenmao.xip --out dist-pak
python3 tools/pack_xip.py tenmao2 --name tenmao2.xip --out dist-pak --no-loader
```

产出 `dist-pak/` 下的 `tenmao.xip` / `tenmao2.xip` + `index.html` + `sw.js`（Service Worker 自动透传 Range 分片并用 `DecompressionStream('brotli')` 解压 `.wasm`/`.js`）。支持 `?pak=tenmao2.xip` 或远程 `.xip` URL。

## 6. 部署

把 `frontend/` 整个目录上传到静态托管，要求：

- 支持 `Range`（返回 206），`.spk` 要能被分片取；
- 不要对 `.spk` 再做 gzip/zstd（包内已压过），保持 `identity`；
- `game.json` 可以短缓存，`.spk` 建议长缓存。

## 排错

| 现象 | 原因 |
|---|---|
| `Frame requires too much memory for decoding` | 打包时用了默认 `wlog=27`；必须 `--zstd=wlog=23` |
| 页面停在“正在解包资源”并报 HTTP 200 | 静态服务器不支持 Range |
| 文本显示成繁体怪字 | 用了标准中文字体；汉化版必须用游戏自带的 alyce（打包脚本已处理） |
| `wasm-bindgen` 版本不匹配 | CLI 版本与 `Cargo.lock` 不一致，装同版本 |
