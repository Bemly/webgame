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
| `zstd` | 打包资源用，1.5+ |
| Python | 3.10+，另需 `fonttools`（`pip install fonttools`） |

`wasm-bindgen` 不在 PATH 里时用 `WASM_BINDGEN=/path/to/wasm-bindgen ./scripts/build-wasm.sh`。

## 1. 打补丁

```bash
./scripts/apply-patches.sh
```

对 submodule 依次应用 `patches/softpal-rs/0001..0005`。已应用过的会自动跳过，
想回到上游原样：`git -C upstream/softpal-rs checkout . && git -C upstream/softpal-rs clean -fd`。

## 2. 编 wasm

```bash
./scripts/build-wasm.sh
```

等价于：

```bash
cd upstream/softpal-rs
cargo build -p pal-vm --release --target wasm32-unknown-unknown
wasm-bindgen --target web --out-dir ../../frontend/pkg \
  target/wasm32-unknown-unknown/release/pal_vm.wasm
```

产物落在 `frontend/pkg/`（`pal_vm.js`、`pal_vm_bg.wasm`、`.d.ts`），已被 `.gitignore` 忽略。
当前 wasm 大小约 14.0 MB（未压缩）。

## 3. 打包游戏资源

```bash
python3 tools/pack_game.py "<游戏目录路径>" [输出目录] [--pal-dll=<Pal.dll 路径>]
```

- 输出目录默认 `frontend/static/`，产出 `game.json` + `game.spk`。
- `--pal-dll` 不填时会在游戏目录里找 `_windows_only/dll/Pal.dll`、`dll/Pal.dll`；
  都没有就只告警（registered 扩展会降级为 Skip）。
- 字体：若游戏自带 `alyce20241129.ttf`（汉化补丁），按 `data/TEXT.DAT` + `data/SCRIPT.SRC`
  实际出现的码位切子集，再以 `fonts/game.ttf` 等别名暴露给引擎。

当前基准：227.30 MB → 176.96 MB（省 22.15%），4 线程约 20 秒。

## 4. 本地预览

```bash
./frontend/start.sh          # 默认 8123
```

打开 <https://localhost:8123/>。

首次需要证书：`./scripts/gen-cert.sh`（写入 `frontend/.certs/`，不入库）。
手机访问用 `https://<本机IP>:8123/`，自签警告选「继续访问」。

**必须**在浏览器里启用 `DecompressionStream('zstd')`。Zen/Firefox 需在 `about:config` 打开
`dom.compression_streams.zstd.enabled`；否则第一次解压就报错。

## 5. 部署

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
