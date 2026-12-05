#!/usr/bin/env python3
"""汉化弹窗：POP_STRING（18 句确认问题横条）+ POP_YES / POP_NO 按钮。

POP_STRING 是一张 336×504 的透明横条，里面按 28px 行距排着 18 句日文确认语，
引擎按 id 取其中一行贴到对话框上。所以译文必须**逐行对齐**原行位，
一行错位后面全串。

POP_YES/POP_NO 是 72×84 的三帧按钮（每帧 28px 高），文字烧在像素里。

输出：新 system.pac（只替换这几个条目，其余原样）。
"""

from __future__ import annotations

import io
import os
import struct
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ui_localize as ul  # noqa: E402

HEADER = 0x804
ENTRY = 40
FONT_PATH = "/System/Library/Fonts/Hiragino Sans GB.ttc"
FONT_INDEX = 2

# 18 行，顺序必须与原图逐行对应（原图行距 28px，首行 y=2）
LINES: list[str] = [
    "要结束游戏吗？",
    "要返回标题画面吗？",
    "要恢复初始设定吗？",
    "要快速存档吗？",
    "要快速读档吗？",
    "要存档吗？",
    "要读档吗？",
    "要覆盖该存档吗？",
    "要复制该存档吗？",
    "要移动该存档吗？",
    "要删除该存档吗？",
    "要前往下一个选项吗？",
    "要返回上一个选项吗？",
    "要删除全部存档吗？",
    "真的要删除所有数据吗？",
    "要删除选中的语音吗？",
    "要删除已勾选的语音吗？",
    "要返回到所选场景吗？",
]

ROW_PITCH = 28
ROW_TOP = 2


def ge_sprite(ge: bytes) -> tuple[int, int, int, int]:
    if ge[:2] != b"GE" or len(ge) < 0x1C:
        return (0, 0, 0, 0)
    ox = struct.unpack_from("<i", ge, 0x04)[0]
    oy = struct.unpack_from("<i", ge, 0x08)[0]
    cw = struct.unpack_from("<I", ge, 0x14)[0]
    ch = struct.unpack_from("<I", ge, 0x18)[0]
    return (ox, oy, max(1, cw), max(1, ch))


STATS: list[tuple[str, int, int, str]] = []


def encode_sprite(
    rgba: Image.Image, sprite: tuple[int, int, int, int], name: str = ""
) -> bytes:
    """PNG 与 AVIF 各编一份，取字节更小的那个，外面套 SPRT 保留原 sprite 元数据。

    AVIF 用与图形资源一致的 quality=55 / alpha_quality=80；按钮图带圆角 alpha，
    alpha 必须高质量，否则圆角会出锯齿。
    """
    cands = []
    b = io.BytesIO()
    rgba.save(b, "PNG", optimize=True)
    cands.append(("PNG", b.getvalue()))
    b = io.BytesIO()
    rgba.save(b, "AVIF", quality=55, alpha_quality=80, speed=4)
    cands.append(("AVIF", b.getvalue()))
    fmt, inner = min(cands, key=lambda kv: len(kv[1]))
    if name:
        STATS.append((name, len(cands[0][1]), len(cands[1][1]), fmt))
    return ul.wrap_sprt(inner, *sprite)


def report() -> None:
    if not STATS:
        return
    print(f"{'条目':28s} {'PNG':>8s} {'AVIF':>8s}  取用")
    for name, p, a, fmt in STATS:
        print(f"{name:28s} {p:>8,} {a:>8,}  {fmt}")
    win = sum(1 for *_x, f in STATS if f == "AVIF")
    print(f"共 {len(STATS)} 条：AVIF 更小 {win} 条，PNG 更小 {len(STATS)-win} 条")


def build_pop_string(src: Image.Image) -> Image.Image:
    """重画横条：透明底 + 18 行居中白字，行位与原图一致。"""
    w, h = src.size
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(out)
    font = ImageFont.truetype(FONT_PATH, 22, index=FONT_INDEX)
    for i, text in enumerate(LINES):
        size = 22
        f = font
        while size > 10:
            f = font.font_variant(size=size)
            box = d.textbbox((0, 0), text, font=f)
            if box[2] - box[0] <= w - 40:
                break
            size -= 1
        box = d.textbbox((0, 0), text, font=f)
        cy = ROW_TOP + i * ROW_PITCH + ROW_PITCH // 2
        x = w / 2 - (box[0] + box[2]) / 2
        y = cy - (box[1] + box[3]) / 2
        d.text((x, y), text, font=f, fill=(255, 255, 255, 255))
    return out


def build_pill(src: Image.Image, text: str, bands: int = 3) -> Image.Image:
    """重画「是 / 否」胶囊按钮。

    不用通用的「按行取众数色」——那条路子在红色底上会把白色字认成底色，
    留下一道白条。这里改为逐行取**左右边缘**（永远不含字）的中位色填满该行，
    alpha 通道原样保留，圆角与渐变形状不受影响，再居中写中文。
    """
    a = np.array(src.convert("RGBA"))
    h, w = a.shape[:2]
    band_h = h // bands
    out = np.zeros_like(a)
    edge = np.r_[1:9, w - 9 : w - 1]
    # 胶囊形状（含圆角抗锯齿）按 4× 超采样绘制，再按每行不透明度缩放
    scale = 4
    shape_big = Image.new("L", (w * scale, band_h * scale), 0)
    ImageDraw.Draw(shape_big).rounded_rectangle(
        [0, scale, w * scale - 1, band_h * scale - 1 - scale],
        radius=int(band_h * 0.42 * scale),
        fill=255,
    )
    shape = np.array(shape_big.resize((w, band_h), Image.LANCZOS)).astype(np.float32) / 255.0

    for b in range(bands):
        y0 = b * band_h
        alpha_rows = np.zeros(band_h, np.float32)
        color_rows = np.zeros((band_h, 3), np.float32)
        last_a, last_c = 255.0, np.array([200.0, 90.0, 80.0])
        for i in range(band_h):
            row = a[y0 + i]
            vis = row[edge][:, 3] > 0
            if vis.sum() >= 4:
                last_c = np.median(row[edge][vis][:, :3], axis=0)
                last_a = float(np.median(row[edge][vis][:, 3]))
            alpha_rows[i] = last_a
            color_rows[i] = last_c
        band = out[y0 : y0 + band_h]
        band[:, :, :3] = color_rows[:, None, :].round()
        band[:, :, 3] = (shape * (alpha_rows[:, None] / 255.0) * 255).round().clip(0, 255)

    img = Image.fromarray(out, "RGBA")
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(FONT_PATH, 20, index=FONT_INDEX)
    for b in range(bands):
        cy = b * band_h + band_h / 2
        box = d.textbbox((0, 0), text, font=font)
        d.text(
            (w / 2 - (box[0] + box[2]) / 2, cy - (box[1] + box[3]) / 2),
            text,
            font=font,
            fill=(255, 255, 255, 255),
        )
    return img
    img = Image.fromarray(out, "RGBA")
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(FONT_PATH, 20, index=FONT_INDEX)
    for b in range(bands):
        cy = b * band_h + band_h / 2
        box = d.textbbox((0, 0), text, font=font)
        d.text(
            (w / 2 - (box[0] + box[2]) / 2, cy - (box[1] + box[3]) / 2),
            text,
            font=font,
            fill=(255, 255, 255, 255),
        )
    return img


def main() -> int:
    pac_path = sys.argv[1]
    png_dir = sys.argv[2]
    out_dir = sys.argv[3] if len(sys.argv) > 3 else "ui_out"
    os.makedirs(out_dir, exist_ok=True)

    header, entries = ul.read_pac(pac_path)
    new_entries = []
    changed = []
    for name, blob in entries:
        key = name.upper()
        if key == "POP_STRING.PGD":
            src = Image.open(os.path.join(png_dir, name + ".png")).convert("RGBA")
            img = build_pop_string(src)
            new_entries.append((name, encode_sprite(img, ge_sprite(blob), name)))
            changed.append(name)
        elif key in ("POP_YES.PGD", "POP_NO.PGD"):
            src = Image.open(os.path.join(png_dir, name + ".png"))
            text = "是" if key == "POP_YES.PGD" else "否"
            new_entries.append(
                (name, encode_sprite(build_pill(src, text), ge_sprite(blob), name))
            )
            changed.append(name)
        else:
            new_entries.append((name, blob))

    cursor = HEADER + ENTRY * len(new_entries)
    index = bytearray()
    body = bytearray()
    for name, blob in new_entries:
        index += name.encode("cp932")[:31].ljust(32, b"\0")
        index += struct.pack("<II", len(blob), cursor)
        body += blob
        cursor += len(blob)
    out_pac = os.path.join(out_dir, os.path.basename(pac_path))
    with open(out_pac, "wb") as fh:
        fh.write(header + bytes(index) + bytes(body))
    print(f"[ui-cn] 替换 {len(changed)} 条：{', '.join(changed)}")
    report()
    print(f"[ui-cn] 写出 {out_pac}  {os.path.getsize(out_pac)} 字节")
    return 0


if __name__ == "__main__":
    sys.exit(main())
