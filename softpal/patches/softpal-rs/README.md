# 补丁说明（对应上游 `5ea58b0`，tag `pre-release`）

按文件名顺序 `git apply`，每个补丁之间不重叠，可以单独检视。

| 文件 | 内容 |
|---|---|
| `0001-host-vfs.patch` | `pal-asset` 资源读取改走宿主回调（`host_fs`）；`ResourceManager` 不再依赖 std::fs；Cargo 依赖调整 |
| `0002-image-video.patch` | 图片/视频桥：`createImageBitmap` 原生解码 + `ImagePending` 异步、`<video>` 零拷贝帧槽、AVFD/PGD 导出工具、分配守卫 |
| `0003-runtime-extcalls.patch` | 脚本运行时：扩展调用落地、文本/场景/存档兼容、`Retry` 回卷重试、按钮与历史查询 |
| `0004-font-render.patch` | 外部 TTF 字面加载（`ab_glyph`）、字体资源解析、栅格化与渲染管线 |
| `0005-wasm-entry.patch` | wasm 入口（canvas/键盘/鼠标/音频）、测试夹具、`pal-script` 示例 |
| `0006-audio-prefetch.patch` | `vendor/cpal` 补丁进 workspace、`vendor/kira` 的 cpal wasm 后端 |
| `0007-text-resolve.patch` | 文本解析：带 record id 的发行版不接受落在字符串中段的裸偏移 |
| `0008-frame-profiling.patch` | `wasm_entry` 帧耗时剖析钩子 |
| `0009-webgl-renderer.patch` | `wasm_render_gl`：WebGL 渲染后端 |
| `0010-release-log-strip.patch` | release 构建剥掉日志 |
| `0011-no-fallback-text.patch` | 去掉文本解析的兜底路径 |
| `0012-text-offset-remap.patch` | TEXT.DAT 转 UTF-8 后按原偏移表重映射（`assets` + `runtime`） |
| `0013-avfp-delta.patch` | `AVFP` 矩形差分解码（补丁块连 alpha 整块盖回 base）、`avfd-export` 模块声明、SOUND 默认音量 voice 100 / bgm 70 |
| `0014-engine-hardening.patch` | 良性日志降为 debug（SYSTEM.INI 解码回退 / 未实现 extcall / PAL 位图字体）、缩放精灵一律双线性采样（抗锯齿）、cpal WebAudio 游标落后时 clamp（点击卡顿断音修复） |

## 重新生成

**只对 `0001`–`0005` 有效。** 那 5 个是按文件分组的「相对上游 HEAD 的完整 diff」，
后面 `0006` 起是在前序补丁之上手写的增量 hunk。直接跑脚本会先 `rm -f *.patch`
再只重生成 0001–0005，把 0006–0014 删掉、且把它们的改动吞进 0001–0003，
导致链断裂。改完 0006 之后的代码时，请按同样方式新增一个 `0015-*.patch`
（手工摘 hunk，或按下面步骤生成相对「已应用状态」的增量）。

生成增量补丁（`0014` 就是这样来的）：

```bash
# 1) 干净上游树 → 应用现有补丁 → **先 commit 成基线**。
#    注意 git apply 只改工作树不进 index；不 commit 就 diff --cached
#    会把整条链的内容都算进增量（0013 之后曾踩过这个坑）。
git archive HEAD | tar -x -C /tmp/pt && cd /tmp/pt && git init -q . && git add -A
git -c user.email=x -c user.name=x commit -qm base
for p in <patches>/0*.patch; do git apply -p1 "$p"; done
git add -A && git -c user.email=x -c user.name=x commit -qm chain
# 2) 覆盖 submodule 当前内容（目录名不带尾斜杠），导出相对基线的纯增量
rsync -a <submodule>/Cargo.lock <submodule>/Cargo.toml <submodule>/crates .
git add -A && git diff --cached --binary > <patches>/0015-xxx.patch
```

`vendor/cpal` 不进补丁：它由主仓库 `vendor/cpal/` 直接跟踪，构建时
`scripts/build-wasm.sh` 会整份铺进 submodule；补丁链里 `0006` 只写
workspace 引用。

验证链是否还能走通：干净树顺序 `git apply` 到最新补丁，再比对产物文件哈希。

## 换上游版本

1. `git -C upstream/softpal-rs fetch && git -C upstream/softpal-rs checkout <new-commit>`
2. `git -C upstream/softpal-rs apply --check patches/softpal-rs/0001-*.patch` 逐个试；
3. 冲突处手工解决后跑 `scripts/export-patches.sh` 重新导出，并在本文件里更新对应提交号。

## 注意

- 补丁里**不含** `.cargo/config.toml`（crates 镜像属于本机环境，不进仓库）。
