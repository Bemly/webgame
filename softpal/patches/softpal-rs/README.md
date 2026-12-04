# 补丁说明（对应上游 `5ea58b0`，tag `pre-release`）

按文件名顺序 `git apply`，每个补丁之间不重叠，可以单独检视。

| 文件 | 内容 |
|---|---|
| `0001-host-vfs.patch` | `pal-asset` 资源读取改走宿主回调（`host_fs`）；`ResourceManager` 不再依赖 std::fs；Cargo 依赖调整 |
| `0002-image-video.patch` | 图片/视频桥：`createImageBitmap` 原生解码 + `ImagePending` 异步、`<video>` 零拷贝帧槽、AVFD/PGD 导出工具、分配守卫 |
| `0003-runtime-extcalls.patch` | 脚本运行时：扩展调用落地、文本/场景/存档兼容、`Retry` 回卷重试、按钮与历史查询 |
| `0004-font-render.patch` | 外部 TTF 字面加载（`ab_glyph`）、字体资源解析、栅格化与渲染管线 |
| `0005-wasm-entry.patch` | wasm 入口（canvas/键盘/鼠标/音频）、测试夹具、`pal-script` 示例 |

## 重新生成

改完 submodule 里的代码后：

```bash
./scripts/export-patches.sh
```

它按上面同样的分组重新导出，新增文件会先 `git add -N` 再进 diff。

## 换上游版本

1. `git -C upstream/softpal-rs fetch && git -C upstream/softpal-rs checkout <new-commit>`
2. `git -C upstream/softpal-rs apply --check patches/softpal-rs/0001-*.patch` 逐个试；
3. 冲突处手工解决后跑 `scripts/export-patches.sh` 重新导出，并在本文件里更新对应提交号。

## 注意

- 补丁里**不含** `.cargo/config.toml`（crates 镜像属于本机环境，不进仓库）。
