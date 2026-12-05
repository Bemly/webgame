import numpy as np
from PIL import Image, ImageDraw, ImageFont

W6 = ImageFont.truetype("/System/Library/Fonts/Hiragino Sans GB.ttc", 20, index=2)
W3 = ImageFont.truetype("/System/Library/Fonts/Hiragino Sans GB.ttc", 20, index=0)

import io, os, struct, sys

GAME = sys.argv[1] if len(sys.argv) > 1 else "."
OUT = os.path.join(os.path.dirname(__file__), "..", "frontend", "static", "SYS_BASE_CN.avif")

# 从 system.pac 解出 SYS_BASE.PGD（AVIF 内容）
pac = open(os.path.join(GAME, "system.pac"), "rb").read()
count = struct.unpack_from("<I", pac, 8)[0]
blob = None
for i in range(count):
    off = 0x804 + 40 * i
    name = pac[off:off + 32].split(b"\0")[0].decode("latin1")
    size, doff = struct.unpack_from("<II", pac, off + 32)
    if name.upper() == "SYS_BASE.PGD":
        blob = pac[doff:doff + size]
        break
assert blob, "SYS_BASE.PGD not found"
img0 = Image.open(io.BytesIO(blob)).convert("RGBA")
img0.save("/tmp/SYS_BASE_raw.png")
BASE = "/tmp/SYS_BASE_raw.png"

img = Image.open(BASE).convert("RGBA")
overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
d = ImageDraw.Draw(overlay)

PANEL = (206, 238, 250, 248)      # 淡蓝底板
PANEL_EDGE = (255, 255, 255, 210)  # 白色描边
LABEL = (0, 66, 86, 255)
CAPTION = (16, 96, 120, 255)

# 气泡：标题、说明两行、以及右侧两个小标题
BUBBLES = [
    # 标题副标题
    (240, 74, 640, 104, "可更改和调整游戏中的系统设置", 11, True),
    # 9 个设置项：标签行 + 说明
    (24, 116, 440, 162, "文本速度", 15, False),
    (24, 166, 440, 204, "自动速度", 15, False),
    (24, 266, 440, 310, "字体类型", 15, False),
    (24, 314, 440, 364, "快进类型", 15, False),
    (24, 366, 440, 392, "选项后解除自动播放", 15, False),
    (24, 414, 440, 454, "选项后解除快进", 15, False),
    (24, 464, 440, 512, "鼠标自动隐藏", 15, False),
    (24, 515, 440, 552, "画面模式", 15, False),
    (24, 565, 440, 604, "效果", 15, False),
    # 右侧两个小标题
    (632, 114, 940, 142, "快捷键功能设置", 14, False),
    (632, 428, 940, 456, "右键功能设置", 14, False),
]

CAPTIONS = {
    "文本速度": "修改消息文本的显示速度",
    "自动速度": "调整自动模式的速度",
    "字体类型": "更改显示文本的字体类型",
    "快进类型": "更改消息快进的方式",
    "鼠标自动隐藏": "在操作一定时间后自动隐藏鼠标指针",
    "画面模式": "更改画面模式",
    "效果": "调整游戏中的特效显示",
}

for x0, y0, x1, y1, text, size, is_sub in BUBBLES:
    d.rounded_rectangle([x0, y0, x1, y1], radius=8, fill=PANEL, outline=PANEL_EDGE, width=2)

for x0, y0, x1, y1, text, size, is_sub in BUBBLES:
    if is_sub:
        d.text((x0 + 14, y0 + 10), text, font=W3.font_variant(size=size), fill=LABEL)
        continue
    cap = CAPTIONS.get(text)
    # 标题与说明合在同一块里：标题占上半，说明占下半
    d.text((x0 + 18, y0 + 8), text, font=W6.font_variant(size=size), fill=LABEL)
    if cap:
        d.text((x0 + 18, y0 + 8 + size + 6), cap, font=W3.font_variant(size=10), fill=CAPTION)

out = Image.alpha_composite(img, overlay)
flat = out.convert("RGB")
cand = []
b = io.BytesIO(); flat.save(b, "AVIF", quality=60, speed=4); cand.append(b.getvalue())
b = io.BytesIO(); flat.save(b, "PNG", optimize=True); cand.append(b.getvalue())
best = min(cand, key=len)
open(OUT, "wb").write(best)
print("saved", OUT, len(best), "bytes (", "AVIF" if best[:4] not in (b"\x89PNG",) else "PNG", ")")
