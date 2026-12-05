#!/usr/bin/env python3
"""汉化 sound / 设置面板的按钮位图。

这些按钮是「大号英文主标 + 小号日文注音」的两行结构（少数只有一行日文）。
注音烧在像素里，所以只重涂注音那几行背景再写中文，主标英文原样保留，
版式与配色都不会走样。

用法：
  python3 tools/ui_cn_sound.py <in.pac> <png_dir> <out_dir>
png_dir 是用 dump-pgd 导出的 PNG（文件名 = 条目名 + .png）。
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
from ui_cn_dialog import encode_sprite, ge_sprite  # noqa: E402

HEADER = 0x804
ENTRY = 40
FONT_PATH = "/System/Library/Fonts/Hiragino Sans GB.ttc"
FONT_INDEX = 2

# 条目 -> (分帧高, 注音行区间(y0,y1,相对单元格), 字号, 译文, 主标字号0=不画)
CAPTION = (24, 36)
BIG = (10, 31)

SPECS: dict[str, tuple[int, tuple[int, int], int, str]] = {
    # 两行：保留大号英文，只换小号注音
    "SOUND_BTN_EXIT.PGD": (40, CAPTION, 11, "返回"),
    "SOUND_BTN_GAMEEND.PGD": (40, CAPTION, 11, "结束游戏"),
    "SOUND_BTN_TITLE.PGD": (40, CAPTION, 11, "返回标题"),
    "SOUND_TAG_LOAD.PGD": (40, CAPTION, 11, "读档画面"),
    "SOUND_TAG_SAVE.PGD": (40, CAPTION, 11, "存档画面"),
    "SOUND_TAG_SOUND.PGD": (40, CAPTION, 11, "声音设定"),
    "SOUND_TAG_SYSTEM.PGD": (40, CAPTION, 11, "系统设定"),
    # 单行大字
    "SOUND_BTN_RESET.PGD": (40, BIG, 15, "恢复默认"),
    "SOUND_BTN_SYS_VOICE_OFF.PGD": (40, BIG, 18, "关闭"),
    "SOUND_BTN_SYS_VOICE_ON.PGD": (40, BIG, 18, "开启"),
    "SOUND_BTN_YAP_OFF.PGD": (40, BIG, 18, "否"),
    "SOUND_BTN_YAP_ON.PGD": (40, BIG, 18, "是"),
    "SOUND_BTN_VAP_OFF.PGD": (40, BIG, 16, "不自动"),
    "SOUND_BTN_VAP_ON.PGD": (40, BIG, 16, "自动"),
    "SOUND_BTN_VSKIP_OFF.PGD": (40, BIG, 18, "否"),
    "SOUND_BTN_VSKIP_ON.PGD": (40, BIG, 18, "是"),
}

SMALL_FILL = (238, 241, 243, 210)
BIG_FILL = (255, 255, 255, 255)


def rebuild(src: Image.Image, cell: int, band: tuple[int, int], size: int, text: str) -> Image.Image:
    a = np.array(src.convert("RGBA"))
    h, w = a.shape[:2]
    out = a.copy()
    edge = np.r_[1:9, w - 9 : w - 1]
    y0, y1 = band
    frames = h // cell
    for f in range(frames):
        base = f * cell
        # 逐行取左右边缘的底色，覆盖注音区；alpha 同步缩放以消掉原字形的 alpha 残影
        for y in range(base + y0, min(base + y1, h)):
            row = a[y]
            vis = row[edge][:, 3] > 0
            if vis.sum() < 2:
                continue
            color = np.median(row[edge][vis][:, :3], axis=0)
            ratio = float(np.median(row[edge][vis][:, 3])) / 255.0
            out[y, :, :3] = color.round()
            out[y, :, 3] = (row[:, 3].astype(np.float32) * ratio).round().clip(0, 255)

    img = Image.fromarray(out.astype(np.uint8), "RGBA")
    d = ImageDraw.Draw(img)
    fill = SMALL_FILL if size <= 12 else BIG_FILL
    font = ImageFont.truetype(FONT_PATH, size, index=FONT_INDEX)
    s = size
    while s > 7:
        f2 = font.font_variant(size=s)
        box = d.textbbox((0, 0), text, font=f2)
        if box[2] - box[0] <= w - 10:
            break
        s -= 1
    f2 = font.font_variant(size=s)
    for fr in range(frames):
        cy = fr * cell + (y0 + y1) / 2
        box = d.textbbox((0, 0), text, font=f2)
        d.text(
            (w / 2 - (box[0] + box[2]) / 2, cy - (box[1] + box[3]) / 2),
            text,
            font=f2,
            fill=fill,
        )
    return img


def main() -> int:
    pac_path, png_dir = sys.argv[1], sys.argv[2]
    out_dir = sys.argv[3] if len(sys.argv) > 3 else "ui_out"
    os.makedirs(out_dir, exist_ok=True)
    header, entries = ul.read_pac(pac_path)

    # 帧高优先取 GE 头里的 cell 高，取不到再用 SPECS 里的默认值
    new_entries, changed, skipped = [], [], []
    for name, blob in entries:
        spec = SPECS.get(name.upper())
        if spec is None:
            new_entries.append((name, blob))
            continue
        png = os.path.join(png_dir, name + ".png")
        if not os.path.isfile(png):
            skipped.append(name)
            new_entries.append((name, blob))
            continue
        cell, band, size, text = spec
        src = Image.open(png)
        sprite = ge_sprite(blob)
        if sprite[3] > 1:
            cell = sprite[3]
        new_entries.append(
            (name, encode_sprite(rebuild(src, cell, band, size, text), sprite, name))
        )
        changed.append(name)

    cursor = HEADER + ENTRY * len(new_entries)
    index, body = bytearray(), bytearray()
    for name, blob in new_entries:
        index += name.encode("cp932")[:31].ljust(32, b"\0")
        index += struct.pack("<II", len(blob), cursor)
        body += blob
        cursor += len(blob)
    out_pac = os.path.join(out_dir, os.path.basename(pac_path))
    with open(out_pac, "wb") as fh:
        fh.write(header + bytes(index) + bytes(body))
    print(f"[sound-cn] 替换 {len(changed)} 条，跳过 {len(skipped)}")
    for n in changed:
        print("   ", n)
    from ui_cn_dialog import report
    report()
    print(f"[sound-cn] 写出 {out_pac}  {os.path.getsize(out_pac)} 字节")
    return 0


if __name__ == "__main__":
    sys.exit(main())
