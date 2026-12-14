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
| `0015-avfd-crosspack-ini-cache.patch` | avfd-export 支持跨包同名差分链（face1/st1 追加包按 pac 内解析，2 号实测 0 链→302 链）并新增 `--pac` 过滤；runtime 的 SYSTEM.INI 解析失败改为缓存空 INI——否则脚本每帧同步重读 spk，嵌套事件循环吞鼠标 down/up 边沿（点击偶发失灵） |
| `0016-button-alpha-hittest.patch` | 按钮命中测试跳过 alpha=0 的精灵——1 号脚本把底部 ADV 工具栏 10 个按钮 alpha=0 隐藏（只留 Q.Save/Q.Load + 名牌旁 VOICE/REC，见 ANI_BTN_FADEIN 机制），此前点空白区域会触发隐形按钮（HIDE 藏文本窗/SKIP 切状态）造成「点了没反应/卡住」 |
| `0017-font-stroke-toolbar-reveal.patch` | Koikake profile 的 effect 3（SYSTEM.INI DEF_FONT_EFFECT=3）不再被丢弃，改画 2px 菱形描边（原版截图证实 Koikake 原生就是描边）；ADV 工具栏 mirror 从「按 QSAVE/QLOAD 名字」泛化为「index<14 的工具栏控件全部跟随 peer alpha」——1 号底部 10 个原版隐藏按钮随 VOICE/REC 渐显出现；peer 集固定为「按钮表 index>=14 的名牌贴片（VOICE/REC）+ 脚本显式设过 alpha 的按钮」，工具栏控件只做跟随者（绝不回灌自己的输出）。**不要用 `entry.alpha>0` 筛 peer**：名牌贴片渐显只改 sprite alpha、entry.alpha 一直是 0，那样筛会把 peer 清零，整条工具栏连同 Q.Save/Q.Load 一起消失（12-06 里奥斯场景实测回归）；顺带修复 9 处 `CoreAssets` 测试夹具缺 `text_offset_map`（test crate 自 0012 起编译不过）与 3 条过时断言（effect3/draw nothing/hidpi nearest），全套 263 测试恢复全绿 |
| `0018-system-ini-mixed-encoding.patch` | `SYSTEM.INI` 混合编码修复：汉化包把原版 Shift-JIS 的个别字符串（2 号是 `PRODUCT_NAME`）用 GBK 直接改写，整份文件过不了任何单编码严格解码，配置被整体丢弃、字号/文本位置/文本框开关全走默认值。新增「整份单编码快速路径原样保留 → 只在整份解不开时按行修复」：逐行 ASCII 直通，其余行用 SJIS/UTF-8/GBK 全试一遍并按假名/私用区打分取最优，仍失败则有损解码保住键值。正常文件零额外开销 |
| `0019-wasm-slim-transition-pending.patch` | WASM 极限瘦身（13.9 MB → 2.29 MB 裸体 / 718 KB brotli）+ 遮罩转场首次丢失修复：① `wasm32` 移除 8.6 MB 内嵌 `default.ttf`（改用游戏包内 TTF）；② `wasm_entry` 脱离 `desktop` feature，不再把 `wgpu`/`winit`/`softbuffer`/`clap` 编进 wasm；③ `wasm32` 裁掉 `wmv-decoder`/`na_mpeg2_decoder`/`png`/`jpeg-decoder`/`symphonia(mp1/mp2/mp3/flac)`；④ `[profile.release]` 开启 `opt-level = "s"` + `lto = "fat"` + `panic = "abort"`；⑤ `SceneTransition::capture` 区分 `ImagePending` 并挂起重试，修复 PNG/AVIF 遮罩转场首次触发时被吞掉的 Bug；⑥ 补齐 3 处集成测试 `CoreAssets::text_offset_map` 夹具 |
| `0020-audio-browser-decode.patch` | 音频解码全面桥接到浏览器原生 `OfflineAudioContext.decodeAudioData`（`senaAudioRequest`），支持 Ogg Opus / Vorbis / WAV / MP3：`AudioSystem` 新增 `LoadedSound::Pending` 并在 `update()` 轮询完自动应用音量/声像/循环点并起播（BGM/Voice/SE/BGV/`.MIX`/按钮音效/历史回放/读档恢复全覆盖）；`wasm32` 彻底移除 `symphonia` 依赖，WASM 进一步降至 **1.93 MiB（2.02 MB）裸体 / 638 KiB brotli** |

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
