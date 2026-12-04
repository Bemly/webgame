#!/usr/bin/env python3
"""删除动画 AVIFS 管线（wasm 侧）：引擎内 AvifBridgeDecoder / MovieContainer::Avif / FrameSource::Avif。

静态 AVIF 图片管线（image.rs 的 ftyp+avif 路径）保留不动。
"""
import sys

P = "/Users/bemly/WorkBuddy/2026-12-03-15-54-43/softpal-rs/crates/pal-vm/src/msprite.rs"
s = open(P).read()
orig_len = len(s)


def cut_between(start, end, expect=1, label=""):
    """删除 [start, end) 区间（start 与 end 都必须唯一出现）。"""
    global s
    assert s.count(start) == expect, f"{label}: start 锚点出现 {s.count(start)} 次"
    assert s.count(end) == expect, f"{label}: end 锚点出现 {s.count(end)} 次"
    i = s.index(start)
    j = s.index(end, i)
    assert j > i, f"{label}: 区间顺序异常"
    s = s[:i] + s[j:]
    print(f"  [cut] {label}: {j - i} 字符")


def drop(text, expect=1, label=""):
    global s
    assert s.count(text) == expect, f"{label}: 期望 {expect} 处，实际 {s.count(text)}"
    s = s.replace(text, "", expect)
    print(f"  [drop] {label}: {len(text)} 字符")


print("1) load_movie 的 Avif 分发")
drop("            MovieContainer::Avif => self.load_avif(name, bytes),\n", label="load_movie 分支")

print("2) load_avif 方法")
cut_between(
    "    /// 动画 AVIF（AV1 流）：表情动画等无声循环视频。\n",
    "    fn insert_loaded(\n",
    label="load_avif",
)

print("3) AvifBridgeDecoder + AvifFrame -> BridgeFrame")
cut_between(
    "/// 动画 AVIF（AV1 流）解码器：宿主（浏览器侧网关）负责逐帧解码，\n",
    "/// ISOBMFF（H.264/HEVC in MP4）视频桥：字节交给宿主 `<video>` 原生硬解，\n",
    label="AvifBridgeDecoder impl",
)
bridge = '''/// 宿主桥接帧：浏览器 `<video>` 解码后由 wasm 按展示时钟顺序消费。
pub(super) struct BridgeFrame {
    pub pts_ms: u32,
    pub width: u32,
    pub height: u32,
    pub rgba: Vec<u8>,
    /// 宿主视频尚未出帧的占位（EMPTY）：advance 拉取循环必须就此停住，
    /// 否则占位源永不 ENDED、pts 永不超时——同一 tick 内死循环。
    pub placeholder: bool,
}

'''
s = s.replace(
    "/// ISOBMFF（H.264/HEVC in MP4）视频桥：字节交给宿主 `<video>` 原生硬解，\n",
    bridge + "/// ISOBMFF（H.264/HEVC in MP4）视频桥：字节交给宿主 `<video>` 原生硬解，\n",
    1,
)
print(f"  [add] BridgeFrame 定义: {len(bridge)} 字符")

print("4) FrameSource::Avif 变体与三处 match 臂")
drop("    Avif(AvifBridgeDecoder),\n", label="FrameSource 变体")
drop(
    "                        FrameSource::Avif(decoder) => entry\n"
    "                            .current_pts_ms\n"
    "                            .saturating_add(decoder.duration_fallback_ms()),\n",
    label="advance end 计算",
)
drop(
    "        FrameSource::Avif(decoder) => match decoder.next_frame()? {\n"
    "            Some(frame) => Ok(Some(PresentedFrame {\n"
    "                pts_ms: frame.pts_ms,\n"
    "                width: frame.width,\n"
    "                height: frame.height,\n"
    "                rgba: frame.rgba,\n"
    "                placeholder: false,\n"
    "            })),\n"
    "            None => Ok(None),\n"
    "        },\n",
    label="next_presented 臂",
)
drop(
    "        FrameSource::Avif(decoder) => {\n"
    "            decoder.restart();\n"
    "            Ok(None)\n"
    "        }\n",
    label="restart_source 臂",
)

print("5) MovieContainer::Avif 变体 + 容器判定")
drop(
    "    /// ISOBMFF 容器（H.264/HEVC in MP4）：浏览器原生 <video> 硬解桥。\n"
    "    Video,\n"
    "    Avif,\n",
    label="MovieContainer 变体",
)
# 补回被一起吃掉的一行 Video 分支
s = s.replace(
    "    Unknown,\n}\n\nfn movie_container",
    "    /// ISOBMFF 容器（H.264/HEVC in MP4）：浏览器原生 <video> 硬解桥。\n"
    "    Video,\n"
    "    Unknown,\n}\n\nfn movie_container",
    1,
)
drop(
    "    } else if is_avif_container(bytes) {\n"
    "        MovieContainer::Avif\n",
    label="movie_container 分支",
)
drop(
    "/// ISOBMFF + AVIF brand（静图 avif / 动画 avis）。\n"
    "fn is_avif_container(bytes: &[u8]) -> bool {\n"
    "    bytes.len() >= 12\n"
    "        && &bytes[4..8] == b\"ftyp\"\n"
    "        && (&bytes[8..12] == b\"avif\" || &bytes[8..12] == b\"avis\" || &bytes[8..12] == b\"av01\")\n"
    "}\n\n",
    label="is_avif_container",
)

print("6) 帧类型重命名 AvifFrame -> BridgeFrame")
n = s.count("AvifFrame")
s = s.replace("AvifFrame", "BridgeFrame")
print(f"  [rename] {n} 处")

open(P, "w").write(s)
print(f"\nmsprite.rs: {orig_len} -> {len(s)} 字符（-{orig_len - len(s)}）")
