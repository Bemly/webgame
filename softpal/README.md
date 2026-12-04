# softpal-web — SoftPAL 引擎的浏览器移植（源码）

把 SoftPAL 视觉小说引擎（Rust）编译成 WebAssembly，游戏资源打包成纯静态文件，
浏览器里直接运行，不需要任何后端。

只放源码。`.pac`、影片、`Pal.dll` 这些由使用者本地提供。

## 结构

```
softpal/
├── upstream/softpal-rs/        git submodule → github.com/xmoezzz/softpal-rs @ 5ea58b0（原样，不改）
├── patches/softpal-rs/         对本仓库 submodule 的补丁，按序号 apply
├── frontend/                   浏览器端：页面、引擎胶水、静态预览服务器
├── tools/                      资源打包与 pac 工具
├── scripts/                    apply / export / build
└── docs/                       构建说明与架构
```

改引擎的方式是「submodule 钉在上游提交 + 补丁」：

- submodule 永远是上游的原样代码，可以直接 `git submodule update` 换版本；
- 所有改动都在 `patches/softpal-rs/*.patch`，按文件名顺序应用；
- 补丁当前对应上游 `5ea58b0`（tag `pre-release`），换上游版本时需要重新导出并对齐。

## 快速开始

```bash
git submodule update --init --recursive
./scripts/apply-patches.sh          # 打补丁
./scripts/build-wasm.sh             # 编 wasm 到 frontend/pkg
python3 tools/pack_game.py "<游戏目录>"   # 打包资源到 frontend/static
./frontend/start.sh                 # 本地预览 http://127.0.0.1:8123/
```

细节见 [docs/BUILD.md](docs/BUILD.md)，运行时架构见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 需要自备的东西（不在仓库里）

| 东西 | 用途 | 从哪来 |
|---|---|---|
| 游戏目录 | 打包资源 | 正版游戏 + 汉化补丁 |
| `Pal.dll` | 引擎判定 registered SoftPAL profile | 游戏自带；打包时 `--pal-dll=<path>` 指定 |

`Pal.dll` 放在游戏目录 `_windows_only/dll/Pal.dll` 时打包脚本会自动找到；
找不到只会告警，结果是注册版扩展调用降级为 Skip。

## 依赖

- Rust + `wasm32-unknown-unknown` target
- `wasm-bindgen` 0.2.130（版本必须与 `Cargo.lock` 里的 `wasm-bindgen` 一致）
- `zstd` 命令行（打包资源）
- Python 3.10+、`fonttools`（切字体子集）

## 许可

`upstream/softpal-rs` 及其补丁遵循上游的 MPL-2.0。
