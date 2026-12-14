# Urge 补丁说明（对应上游 `e81bd269d798c51f683d707c6714311e2c2a95aa`，MIT）

引擎源码是 submodule `RGSS/blacksouls/urge/upstream/urge`（`Admenri/urge`），
本地改动全按序号放这里，**不在 submodule 工作区里裸改**。与
`softpal/patches/softpal-rs` 同一套路。

| 文件 | 内容 |
|---|---|
| `0001-avif-decode.patch` | AVIF 图片解码：新增 `core/canvas/avif_loader.{h,cc}`（`LoadSurfaceWithAvif()`，走 libavif，非 AVIF 扩展名回退 `IMG_LoadTyped_IO`）；`bitmap.cc` / `image.cc` 的 `Bitmap(filename)` 与 `Image(filename)` 改调它；`core/CMakeLists.txt` 把 `dav1d libavif` 链进 `urge-core`（`dav1d` 从「仅 URGE_ENABLE_VIDEO」里挪出来）；`third_party/CMakeLists.txt` 恒建 dav1d 并 `include(cmake/libavif.cmake)`；新增 `third_party/cmake/libavif.cmake`（只列 `src/*.c` 的精简静态库目标，解码器复用树内 dav1d，`AVIF_CODEC_DAV1D=1`）。游戏侧因此可以把 CG/角色图转成 AVIF 而不必依赖 SDL_image 的 AVIF 支持。 |

## 前置依赖（不在补丁里）

`third_party/libavif` 是独立的上游仓库检出，**未做任何修改**，需要手工铺进 submodule
（`vendor/` 整体不进主仓库，所以它也不在版本控制里）：

```bash
git -C upstream/urge clone --depth 1 --branch v1.2.1 \
    https://github.com/AOMediaCodec/libavif.git third_party/libavif
# 锁定 fcb084c9387e367750f5375e462005ce298f57cc
```

`libavif.cmake` 里写的是 `third_party/libavif/` 这个树内路径，不做 FetchContent，
缺目录就是 configure 失败——和上游对 SDL/zlib 的处理方式一致。

## 构建

```bash
cd RGSS/blacksouls/urge
./scripts/apply-patches.sh                      # 打补丁（幂等，已应用会 skip）
source vendor/emsdk/emsdk_env.sh                # 提供 emcc / EMSDK
cmake --preset emscripten-wasm32                # 需 Ninja；toolchain 走 cmake/emscripten.toolchain.cmake
cmake --build --preset emscripten-wasm32
# 产物 upstream/urge/build/emscripten-wasm32/app/Game.{wasm,js}（未剥符号约 91 MiB）
./prepare.py                                    # 剥自定义 section + brotli 预压 → web/
```

`build/emscripten-wasm32/CMakeCache.txt` 记的是绝对路径。**挪动过 submodule 目录之后
必须删掉 `build/` 重新 configure**，否则缓存里还是旧路径。

## 维护

- 改完引擎跑 `./scripts/export-patches.sh` 刷新本目录，脚本只导出它显式列出的路径，
  并会在遇到清单外的编号时直接报错退出（softpal 那边 `rm -f *.patch` 吞掉手工补丁的坑，
  这里堵住了）。
- **`third_party/ruby/win32/*.bat` 的改动不要导进来**：上游 `.gitattributes` 是
  `* text=auto eol=crlf`，构建过程会碰这几个批处理文件，产生整文件行尾抖动（实测
  590 行噪音），不是本地功能。
- **`bind/api_reference.json` 不进补丁**：它由 `bind/gen_api_json.py` 在构建时重生成，
  补丁里带上只会让每次导出都多一个 `generated_at` 时间戳抖动。
