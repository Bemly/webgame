#!/usr/bin/env python3
"""底图上的文字替换：SOUND_BASE / TITLE_BTN 这类把文字烧在位图里的资源。

做法：在给定盒子里判定「比背景暗」的像素为原文字，用最近背景像素填平
（距离变换 + 轻度高斯），再按原文颜色/字号写中文。因为在文字笔画范围内
修补，背景渐变与纹理不会被整块覆盖。

用法：
    python3 tools/ui_cn_base.py <system.pac> <png 目录> <输出目录>
"""
from __future__ import annotations

import io
import os
import struct
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy import ndimage

FONT = "/System/Library/Fonts/Hiragino Sans GB.ttc"
FONT_W3 = 0
FONT_W6 = 2

# SOUND_BASE：左侧 10 行标签。盒子右端是每行日文实测的右边界 + 4px，
# 收得越紧，背景纹理（大号男女符号）被插值抹掉的面积越小；再往右是 "Min"。
SOUND_ROWS = [
    ((44, 123, 179, 137), "主音量", 13),
    ((44, 174, 165, 187), "BGM 音量", 13),
    ((44, 223, 147, 236), "音效音量", 13),
    ((44, 274, 183, 287), "系统SE音量", 13),
    ((44, 323, 170, 337), "配音音量", 13),
    ((44, 373, 185, 387), "配音中BGM音量", 12),
    ((44, 423, 186, 437), "背景配音音量", 12),
    ((44, 474, 156, 488), "配音快进", 13),
    ((44, 524, 171, 538), "配音自动声像", 12),
    ((44, 574, 153, 588), "系统语音", 13),
    ((774, 124, 992, 138), "角色语音音量", 13),
]
# 副标题从 x=296 起（左边 150..270 是标题艺术字的下缘）
SOUND_LEAD = ((296, 78, 620, 96), "可更改和调整游戏中的声音设置。", 13)


def decode_sprt(blob: bytes):
    """SPRT + (offset_x, offset_y, cell_w, cell_h) + 宿主可解码图。"""
    if blob[:4] != b"SPRT":
        raise ValueError("not SPRT")
    ox, oy, cw, ch = struct.unpack_from("<iiII", blob, 4)
    return (ox, oy, cw, ch), blob[20:]


def encode_sprt(inner: bytes, sprite) -> bytes:
    ox, oy, cw, ch = sprite
    cands = []
    b = io.BytesIO()
    inner_img.save(b, "PNG", optimize=True)
    cands.append(b.getvalue())
    b = io.BytesIO()
    inner_img.save(b, "AVIF", quality=55, alpha_quality=80, speed=4)
    cands.append(b.getvalue())
    return b"SPRT" + struct.pack("<iiII", ox, oy, cw, ch) + min(cands, key=len)


def refill(arr: np.ndarray, box, pad_up: int = 5, pad_dn: int = 5, grow: int = 3) -> np.ndarray:
    """把盒子里整块用「上下相邻空白行」的垂直插值重建。

    只替换深色像素（mask 法）会漏掉抗锯齿边缘，在中文右侧留下一串浅色碎点，
    比纹理被抹平更显眼。这里改成整块重建：文字行上下各有 ~18px 空白背景，
    插值条带与周围渐变几乎一致；盒子右端按每行实测的文字宽度收窄，
    把背景纹理的损失降到最小。
    """
    x0, y0, x1, y1 = box
    x1 = min(x1, arr.shape[1])
    h = arr.shape[0]
    y0 = max(0, y0 - grow)
    y1 = min(h, y1 + grow)
    top = arr[max(0, y0 - pad_up) : y0, x0:x1].mean(axis=0)
    bot = arr[y1 : min(h, y1 + pad_dn), x0:x1].mean(axis=0)
    out = arr.copy()
    n = max(1, y1 - y0)
    for i in range(n):
        t = (i + 0.5) / n
        out[y0 + i, x0:x1] = np.clip(top * (1 - t) + bot * t, 0, 255).astype(np.int16)
    return out


def text_color(arr: np.ndarray, box) -> tuple[int, int, int]:
    x0, y0, x1, y1 = box
    sub = arr[y0:y1, x0:x1]
    lum = sub[:, :, :3].mean(axis=2)
    mask = lum < lum.mean() - 30
    if not mask.any():
        return (10, 80, 102)
    px = np.median(sub[mask][:, :3], axis=0)
    return tuple(int(v) for v in px)


def draw_cn(img: Image.Image, box, text: str, size: int, color, weight=FONT_W6, shadow=None):
    x0, y0, x1, y1 = box
    font = ImageFont.truetype(FONT, size, index=weight)
    layer = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    bbox = d.textbbox((0, 0), text, font=font)
    h = bbox[3] - bbox[1]
    # 垂直对齐到盒子中线（用 ascender 修正中文基线）
    y = y0 + ((y1 - y0) - h) // 2 - bbox[1]
    if shadow:
        d.text((x0 + 1, y + 1), text, font=font, fill=shadow)
    d.text((x0, y), text, font=font, fill=color)
    img.alpha_composite(layer)


# 标题按钮：400x50 一条、3 帧（普通/悬停/按下），文字在左侧纯色区，右侧是斜纹装饰。
# 只抹 x 18..340 内的文字像素，右侧纹理一字不动。
TITLE_TEXT = {
    "TITLE_BTN_CONTINUE.PGD": "继续游戏",
    "TITLE_BTN_START.PGD": "新游戏",
    "TITLE_BTN_LOAD.PGD": "读取存档",
    "TITLE_BTN_EXTRA.PGD": "附加内容",
    "TITLE_BTN_SYSTEM.PGD": "系统设定",
    "TITLE_BTN_END.PGD": "结束游戏",
    "TITLE_BTN_CG.PGD": "CG 鉴赏",
    "TITLE_BTN_REPLAY.PGD": "场景回放",
    "TITLE_BTN_MOVIE.PGD": "开场影片",
    "TITLE_BTN_FAVORITE.PGD": "收藏语音",
    "TITLE_BTN_CREDIT.PGD": "制作人员",
    "TITLE_BTN_RETURN.PGD": "返回",
}
TITLE_BOX = (18, 340)  # x0, x1


def clean_text_pixels(arr, y0, y1, x0=18, x1=340):
    """按列重建按钮文字区（y0/y1 是整帧的上下边界）。

    实测 400x50 的按钮里，文字占 y 8..43（std 从 y8 起跳、y44 回落），
    y 1..7 与 y 44..48 是纯背景（std < 2.2），y 0 / y 49 是边缘暗线。
    所以采样带取 2..6 与 44..47，重建 8..44——采样带一旦碰到字母的
    顶部或 descender，整列会被染成那个亮度，出现竖条纹。
    """
    # 逐行水平线性插值：每行取文字区左右两侧各 3px 的平均色当端点，线性铺满。
    # 这是唯一对三帧都成立的做法——第 1/3 帧背景就是水平渐变，第 2 帧（悬停）
    # 背景中间有一块高光，插值会把高光抹平但左右衔接连续，不会出现矩形接缝、
    # 竖条，也不会像阈值法那样把笔画补成骷髅状轮廓。
    out = arr.copy()
    for y in range(y0 + 4, min(y0 + 48, arr.shape[0])):
        left = arr[y, x0 - 4 : x0 - 1].mean(axis=0)
        right = arr[y, x1 + 1 : x1 + 4].mean(axis=0)
        n = x1 - x0
        t = (np.arange(n) + 0.5) / n
        out[y, x0:x1] = np.clip(left[None, :] * (1 - t[:, None]) + right[None, :] * t[:, None], 0, 255).astype(np.int16)
    return out


def process_title_btn(img: Image.Image, text: str) -> Image.Image:
    arr = np.array(img.convert("RGBA")).astype(np.int16)
    h = arr.shape[0]
    band = h // 3
    for i in range(3):
        y0, y1 = i * band, (i + 1) * band
        arr = clean_text_pixels(arr, y0, y1)
    tmp = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA")
    # 每帧单独写字，颜色取该帧文字原色（白/浅青），垂直居中
    for i in range(3):
        y0, y1 = i * band, (i + 1) * band
        color = (240, 252, 253, 255)
        draw_cn(tmp, (22, y0 + 2, 330, y1 - 2), text, 27, color, weight=FONT_W6)
    return tmp


def process_sound_base(img: Image.Image) -> Image.Image:
    arr = np.array(img.convert("RGBA")).astype(np.int16)
    for box, text, size in SOUND_ROWS:
        color = text_color(arr, box)
        arr = refill(arr, box)
        tmp = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA")
        draw_cn(tmp, box, text, size, color)
        arr = np.array(tmp).astype(np.int16)
    box, text, size = SOUND_LEAD
    color = text_color(arr, box)
    arr = refill(arr, box, pad_up=2, pad_dn=4)
    tmp = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8), "RGBA")
    draw_cn(tmp, box, text, size, color, weight=FONT_W3)
    return tmp


def pack_sprt(sprite, img: Image.Image):
    """PNG / AVIF 各编一份取小，外面套回原 SPRT 头（偏移 + cell 尺寸）。"""
    cands = []
    b = io.BytesIO()
    img.save(b, "PNG", optimize=True)
    cands.append(b.getvalue())
    b = io.BytesIO()
    img.save(b, "AVIF", quality=55, alpha_quality=80, speed=4)
    cands.append(b.getvalue())
    best = min(cands, key=len)
    kind = "PNG" if best[:1] == b"\x89" else "AVIF"
    return b"SPRT" + struct.pack("<iiII", *sprite) + best, kind


def main() -> int:
    pac_path, out_dir = sys.argv[1], sys.argv[2]
    blob = open(pac_path, "rb").read()
    n = struct.unpack_from("<I", blob, 8)[0]
    entries = []
    for i in range(n):
        q = 0x804 + 40 * i
        name = blob[q : q + 32].split(b"\0")[0].decode("cp932", "replace")
        size, off = struct.unpack_from("<II", blob, q + 32)
        entries.append((name, blob[off : off + size]))

    out = []
    changed = []
    for name, data in entries:
        if name == "SOUND_BASE.PGD":
            sprite, inner = decode_sprt(data)
            img = process_sound_base(Image.open(io.BytesIO(inner)).convert("RGBA"))
            new, kind = pack_sprt(sprite, img)
            out.append((name, new))
            changed.append((name, len(data), len(new), kind))
        elif name in TITLE_TEXT:
            sprite, inner = decode_sprt(data)
            img = process_title_btn(Image.open(io.BytesIO(inner)).convert("RGBA"), TITLE_TEXT[name])
            new, kind = pack_sprt(sprite, img)
            out.append((name, new))
            changed.append((name, len(data), len(new), kind))
        else:
            out.append((name, data))

    os.makedirs(out_dir, exist_ok=True)
    dst = os.path.join(out_dir, os.path.basename(pac_path))
    head_len = 0x804 + 40 * n
    body = bytearray()
    records = []
    cursor = head_len
    for name, data in out:
        records.append((name, len(data), cursor))
        body += data
        cursor += len(data)
    head = bytearray(blob[:head_len])
    for i, (name, size, off) in enumerate(records):
        q = 0x804 + 40 * i
        nb = name.encode("cp932")[:31]
        head[q : q + 32] = nb + b"\0" * (32 - len(nb))
        struct.pack_into("<II", head, q + 32, size, off)
    open(dst, "wb").write(bytes(head) + bytes(body))
    for name, before, after, kind in changed:
        print(f"[cn-base] {name:26s} {before:7d} -> {after:7d}  ({kind})")
    print(f"[cn-base] {len(changed)} 条，写出 {dst}  {os.path.getsize(dst):,} 字节")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
