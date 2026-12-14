# softpal-web — SoftPAL 引擎的浏览器移植（源码）

把 SoftPAL 视觉小说引擎（Rust）编译成 WebAssembly，游戏资源打包成纯静态文件，
浏览器里直接运行，不需要任何后端。

只放源码。`.pac`、影片、`Pal.dll` 这些由使用者本地提供。

## 结构

```
softpal/
├── upstream/softpal-rs/        git submodule → github.com/xmoezzz/softpal-rs @ 5ea58b0（原样，不改）
├── patches/softpal-rs/         对本仓库 submodule 的补丁（0001–0020），按序号 apply
├── frontend/                   公共浏览器端：选游页、引擎胶水、静态预览服务器、pkg/（wasm）
├── games/<游戏名>/              各游戏独立资源包（game.spk + game.json，本地打包产物不入库）
├── vendor/cpal/                打过 WebAudio 预排游标补丁的 cpal 副本
├── tools/                      资源打包、pac 转换与自动化验证工具
├── scripts/                    apply / build / gen-cert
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
python3 tools/pack_game.py "<游戏目录>" games/<游戏名>   # 打包资源到 games/<游戏名>/
./scripts/gen-cert.sh               # 生成局域网 HTTPS 证书（首次）
./frontend/start.sh                 # https://localhost:8123/ （选游页，或 /?game=<游戏名>）
```

细节见 [docs/BUILD.md](docs/BUILD.md)，运行时架构见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

## 需要自备的东西（不在仓库里）

| 东西 | 用途 | 从哪来 |
|---|---|---|
| 游戏目录 | 打包资源 | 正版游戏 + 汉化补丁 |
| `Pal.dll` | 引擎判定 registered SoftPAL profile | 游戏自带；打包时 `--pal-dll=<path>` 指定 |

`Pal.dll` 放在游戏目录 `_windows_only/dll/Pal.dll` 时打包脚本会自动找到；
找不到只会告警，结果是注册版扩展调用降级为 Skip。

汉化补丁会重新编译 `data/SCRIPT.SRC`，个别补丁把主标题等待循环的条件改成了常量 0
（开机 / 回标题时只闪一帧标题就自动进正文）。打包前先检查：

```bash
python3 tools/fix_title_loop.py --check "<游戏目录>/data/SCRIPT.SRC"   # 有问题加 --fix
```

## 手机 / 局域网

`start.sh` 监听 `0.0.0.0`，启动时会打印本机地址。手机与电脑连同一 Wi-Fi 后打开：

```
https://<本机IP>:8123/
```

必须是 HTTPS：OPFS 缓存只在 secure context 下存在，`http://192.168.x.x` 会直接失败。
自签证书第一次会弹警告，选「继续访问」即可（也可以把 `.certs/ca.crt` 装到手机上彻底免警告）。

换网络后 IP 变化，重跑 `scripts/gen-cert.sh` 重签一次。

移动端：竖屏时画面自动转 90°（当成横屏铺满），控制条上的「旋转」可以手动切 0/90/180/270。
轻点推进、长按 = 右键（隐藏 UI / 回退）。

## 文本编码

汉化版原始 TEXT.DAT 是「cp932 字节 + 字体私用映射」：直接解码得到的是假名/日文汉字，
靠 alyce 字体把中文字形顶到 JIS 码位上。`tools/text_to_utf8.py` 会把它们转成真 Unicode：

```bash
python3 tools/text_to_utf8.py "<游戏目录>"   # 产出 data/TEXT.DAT.utf8
```

原理：alyce 里同一轮廓出现两次（真字码位 + 被占用的 JIS 码位），原文字节必须是合法
Shift-JIS，而简体真字通常不在 JIS 范围，于是取「不能编码为 Shift-JIS」的那个。
`pack_game.py` 发现有 `TEXT.DAT.utf8` 就用它顶替 `data/TEXT.DAT`，并在 `game.json`
写 `nls: utf8`，前端据此锁定解码方式（编码下拉会灰掉，避免选错乱码）。

## UI 图汉化

设置界面的文字烧在位图里（TEXT.DAT 之外），`tools/ui_localize.py` 负责重绘：

```bash
# 1) 导出原图（引擎自解码，保证逐字节一致）
cargo build --release --features cli --bin pgd-export-rgba   # 在 upstream/softpal-rs
./target/release/pgd-export-rgba <临时目录> --work _w --min-entry 0
python3 - <<'PY'   # raw -> png（见 tools/ui_localize.py 顶部注释）
# 2) 生成中文版背景
python3 tools/sysbase_cn.py "<游戏目录>"      # -> frontend/static/SYS_BASE_CN.avif
# 3) 重绘按钮并写回 system.pac
SYS_BASE_CN=frontend/static/SYS_BASE_CN.avif   python3 tools/ui_localize.py "<游戏目录>/system.pac" <png目录> <输出目录>
```

被替换的条目统一包成 `SPRT` 容器（20 字节头 + 宿主图）：头里带原 PGD 的摆放偏移与
cell 尺寸，引擎据此摆放 sprite 和切状态帧——没有它整张 sprite 会画在 (0,0) 且四条
状态全部叠出、点击热区错位。元数据用 `tools/fix_sprite_meta.py` 从一份未修改的原始
pac 按条目名补齐（之前 avify 过的 70 张同样受益）。

做法：按钮图是「标题条 + 若干 40px 按钮」的规则结构，逐行取该行出现最多的量化颜色
重建背景（保留圆角与逐行不透明度），再用 Hiragino Sans GB W6 写中文；半透明的
动画中间帧借用最不透明那条的颜色。SYS_BASE 的标签压在纹理背景上，擦除会留拖影，
改为给每个设置项画半透明淡蓝卡片（与按钮风格统一）。输出统一 AVIF（43 张按钮
235 KB -> 108 KB，PNG 的 0.46 倍；SVG 不适用：照片级像素且 `createImageBitmap`
不接 SVG，WebP 引擎不支持）。译名表在 `ui_localize.py` 的 `STRINGS`。

## 依赖

- Rust + `wasm32-unknown-unknown` target
- `wasm-bindgen` 0.2.130（版本必须与 `Cargo.lock` 里的 `wasm-bindgen` 一致）
- `binaryen`（`wasm-opt`，可选但强烈推荐，release 构建自动执行 `-Os` 压缩与剥离）
- `brotli` 命令行（打包资源默认 `-q 11`，同时预压 `pal_vm_bg.wasm.br`）
- `zstd` 命令行（`--codec=zstd` 时用，`-19 --zstd=wlog=23`）
- Python 3.10+、`fonttools`（切字体子集）

运行时要求：`game.spk` 的每条目压缩帧靠浏览器 `DecompressionStream` 解，
帧格式记在 `game.json` 的 `m` 字段（0 原样 / 1 zstd / 2 brotli）。默认 brotli，
需要支持 `DecompressionStream('brotli')` 的浏览器（Firefox / Zen 已支持；
Chrome、Edge 实测不支持 brotli 与 zstd 的这组格式，会直接报错提示）。

## 许可

`upstream/softpal-rs` 及其补丁遵循上游的 MPL-2.0。
