#!/usr/bin/env python3
"""把 system.pac 里带日文的 UI 位图重绘成中文。

做法：这些按钮图是「一条标题 + 若干条 40px 按钮」的规则结构，文字烧在像素里。
工具按条重建背景（逐行取该行主导色，用平滑后的颜色序列重涂），保留圆角 alpha
形状，再用中文字体把译文居中写回。三条按钮的不透明度差异只是动画中间态，
统一按最不透明的那条的颜色重建，视觉更干净。

输出 PNG（引擎按魔数识别，走浏览器原生解码），条目名不变。
"""
from __future__ import annotations

import io
import os
import struct
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

HEADER = 0x804
ENTRY = 40
FONT_PATH = "/System/Library/Fonts/Hiragino Sans GB.ttc"
FONT_INDEX = 2  # W6

# 条目 -> 主文字（标题条与按钮条共用）。band 布局见 LAYOUTS。
STRINGS: dict[str, str] = {
    "SYS_BTN_CHECK00.PGD": "关闭",
    "SYS_BTN_CHECK01.PGD": "快进",
    "SYS_BTN_CHECK02.PGD": "存档",
    "SYS_BTN_CHECK03.PGD": "系统",
    "SYS_BTN_CHECK04.PGD": "无功能",
    "SYS_BTN_CHECK05.PGD": "读档",
    "SYS_BTN_CHECK06.PGD": "自动",
    "SYS_BTN_CHECK07.PGD": "回想",
    "SYS_BTN_CHECK08.PGD": "隐藏文本",
    "SYS_BTN_AUTO_OFF.PGD": "关闭",
    "SYS_BTN_AUTO_ON.PGD": "开启",
    "SYS_BTN_EFFECT_OFF.PGD": "关",
    "SYS_BTN_EFFECT_ON.PGD": "开",
    "SYS_BTN_SKIP_OFF.PGD": "关闭",
    "SYS_BTN_SKIP_ON.PGD": "开启",
    "SYS_BTN_TSKIP_OFF.PGD": "仅已读",
    "SYS_BTN_TSKIP_ON.PGD": "全部",
    "SYS_BTN_URA_OFF.PGD": "关",
    "SYS_BTN_URA_ON.PGD": "开",
    "SYS_BTN_WINDOW_OFF.PGD": "窗口",
    "SYS_BTN_WINDOW_ON.PGD": "全屏",
    "SYS_BTN_FONT00.PGD": "黑体",
    "SYS_BTN_FONT01.PGD": "宋体",
    "SYS_BTN_FONT02.PGD": "默认",
    "SYS_BTN_PCMODE.PGD": "PC 模式",
    "SYS_BTN_TABMODE.PGD": "平板模式",
    "SYS_BTN_CURSOR_05.PGD": "5 秒",
    "SYS_BTN_CURSOR_10.PGD": "10 秒",
    "SYS_BTN_CURSOR_20.PGD": "20 秒",
    "SYS_BTN_CURSOR_OFF.PGD": "关闭",
    "SYS_BTN_URAMODE.PGD": "隐藏开关",
    "SYS_SCUT_MENU00.PGD": "系统",
    "SYS_SCUT_MENU01.PGD": "存档",
    "SYS_SCUT_MENU02.PGD": "读档",
    "SYS_SCUT_MENU03.PGD": "快存",
    "SYS_SCUT_MENU04.PGD": "快读",
    "SYS_SCUT_MENU05.PGD": "快进",
    "SYS_SCUT_MENU06.PGD": "自动",
    "SYS_SCUT_MENU07.PGD": "回想",
    "SYS_SCUT_MENU08.PGD": "隐藏文本",
    "SYS_SCUT_MENU09.PGD": "语音重放",
    "SYS_SCUT_MENU10.PGD": "切换画面",
    "SYS_SCUT_MENU11.PGD": "无效",
}

# (宽, 高) -> (条数, 标题条是否单独) 依据原图实测
LAYOUTS: dict[tuple[int, int], tuple[int, bool]] = {
    (72, 84): (3, False),  # POP_YES / POP_NO：三帧同文的「是 / 否」按钮
    (112, 160): (4, True),
    (200, 160): (4, True),
    (170, 160): (4, True),
    (95, 160): (4, True),
    (130, 160): (4, True),
    (144, 80): (4, False),
    (170, 40): (1, False),
}


def read_pac(path: str):
    data = open(path, "rb").read()
    count = struct.unpack_from("<I", data, 8)[0]
    entries = []
    for i in range(count):
        off = HEADER + ENTRY * i
        name = data[off:off + 32].split(b"\0")[0].decode("latin1")
        size, data_off = struct.unpack_from("<II", data, off + 32)
        entries.append((name, data[data_off:data_off + size]))
    return data[:HEADER], entries


def row_color(arr, y, y0, y1):
    """该行出现最多的量化颜色。不过滤亮度——白底和黑底都可能是背景。"""
    a = arr[y, :, 3]
    vis = a > 40
    if vis.sum() < 12:
        return None
    px = arr[y, vis, :3].astype(np.float32)
    q = (px.astype(np.int32) >> 3)
    keys = q[:, 0] * 4096 + q[:, 1] * 64 + q[:, 2]
    vals, counts = np.unique(keys, return_counts=True)
    return px[keys == vals[counts.argmax()]].mean(axis=0)


def drop_outliers(seq, tol=40.0):
    """文字占满整行时众数会变成字色。判据是「与两侧差异远大于两侧彼此差异」：
    渐变造成的正常跳变（灰条接白条）两侧差异大，不会被误判。"""
    out = list(seq)
    for i in range(1, len(seq) - 1):
        prev, cur, nxt = seq[i - 1], seq[i], seq[i + 1]
        if prev is None or cur is None or nxt is None:
            continue
        jump = np.abs(cur - prev).mean() + np.abs(cur - nxt).mean()
        base = np.abs(prev - nxt).mean()
        if jump > base + 2 * tol:
            out[i] = None
    idx = [i for i, c in enumerate(out) if c is not None]
    for i, c in enumerate(out):
        if c is None and idx:
            near = min(idx, key=lambda j: abs(j - i))
            out[i] = out[near]
    return out


def smooth(seq, k=5):
    half = k // 2
    out = []
    for i in range(len(seq)):
        win = [seq[j] for j in range(max(0, i - half), min(len(seq), i + half + 1))
               if seq[j] is not None]
        out.append(np.median(np.array(win), axis=0) if len(win) >= 2 else seq[i])
    return out


def sample_band(arr, y0, y1):
    raw = [row_color(arr, y, y0, y1) for y in range(y0, y1 + 1)]
    if y1 - y0 < 8:
        # 单行高的细条：整条一个色
        known = [c for c in raw if c is not None]
        base = np.median(np.array(known), axis=0) if known else None
        raw = [base for _ in raw]
    colors = drop_outliers(raw)
    alphas = []
    for y in range(y0, y1 + 1):
        a = arr[y, :, 3]
        vis = a > 40
        alphas.append(float(np.percentile(a[vis], 20)) if vis.sum() >= 12 else None)
    colors = smooth(colors)
    first = next((c for c in colors if c is not None), np.array([180.0, 90.0, 70.0]))
    colors = [first if c is None else c for c in colors]
    # alpha 同样平滑并补全（缺失行取邻近值），避免文字行 alpha 偏高留下字形
    known_alpha = [a for a in alphas if a is not None]
    default_alpha = float(np.median(known_alpha)) if known_alpha else 255.0
    alphas = smooth([default_alpha if a is None else a for a in alphas])
    return colors, alphas


def draw_text(arr, y0, y1, text, fill, stroke, stroke_w, ratio=0.78, font=None):
    img = Image.fromarray(arr, "RGBA")
    d = ImageDraw.Draw(img)
    size = max(8, int((y1 - y0 + 1) * 0.62))
    while size > 7:
        f = font.font_variant(size=size)
        box = d.textbbox((0, 0), text, font=f, stroke_width=stroke_w)
        if box[2] - box[0] <= arr.shape[1] * ratio:
            break
        size -= 1
    f = font.font_variant(size=size)
    box = d.textbbox((0, 0), text, font=f, stroke_width=stroke_w)
    cx = arr.shape[1] / 2 - (box[0] + box[2]) / 2
    cy = (y0 + y1 + 1) / 2 - (box[1] + box[3]) / 2
    d.text((cx, cy), text, font=f, fill=fill, stroke_width=stroke_w, stroke_fill=stroke)
    arr[:, :, :] = np.array(img)


def rounded_alpha(w, h, y0, y1, radius, row_alpha):
    """圆角形状（x 方向抗锯齿）× 逐行不透明度（保留原图的半透明面板）。"""
    scale = 4
    big = Image.new("L", (w * scale, h * scale), 0)
    d = ImageDraw.Draw(big)
    d.rounded_rectangle([0, y0 * scale, w * scale - 1, (y1 + 1) * scale - 1],
                        radius=radius * scale, fill=255)
    shape = np.array(big.resize((w, h), Image.LANCZOS)).astype(np.float32) / 255.0
    out = shape.copy()
    for i, a in enumerate(row_alpha):
        out[y0 + i] *= a / 255.0
    return (out * 255).round().clip(0, 255)


def wrap_sprt(inner: bytes, offset_x: int, offset_y: int, cell_w: int, cell_h: int) -> bytes:
    """SPRT 容器：宿主解码图 + 原 PGD 的 sprite 元数据（摆放偏移 / cell 尺寸）。"""
    return b"SPRT" + struct.pack("<iiII", offset_x, offset_y, cell_w, cell_h) + inner


def rebuild_button_png(blob: bytes, text: str, sprite: tuple[int, int, int, int]) -> bytes:
    img = Image.open(io.BytesIO(blob)).convert("RGBA")
    arr = np.array(img)
    h, w = arr.shape[:2]
    n, _flag = LAYOUTS[(w, h)]
    band_h = h // n

    bands = []
    for i in range(n):
        y0 = i * band_h
        y1 = min(h - 1, y0 + band_h - 1)
        bands.append((y0, y1, *sample_band(arr, y0, y1)))

    if n == 1:
        # 单条标签：用首尾行（一定没有字）的颜色作为整条底色
        y0, y1 = bands[0][0], bands[0][1]
        edge = [c for c in (row_color(arr, y0 + 1, y0, y1), row_color(arr, y1 - 1, y0, y1))
                if c is not None]
        if edge:
            base = np.median(np.array(edge), axis=0)
            bands[0] = (y0, y1,
                        [base] * (y1 - y0 + 1),
                        bands[0][3])

    # 首条是深青色的标题条？按钮类图的第一条通常整体偏青（R < G），
    # 而三态按钮的首条与其余同色。
    head = bands[0][2][band_h // 2]
    has_header = head is not None and head[0] + 40 < head[1]

    # 半透明的条是动画中间帧（颜色被白光污染），借用最不透明那条的颜色；
    # 实心条各自保留自己的颜色（选项列表里每行的选中/未选中底色不同）。
    opaque = [b for b in bands if max(a for a in b[3] if a) > 250]
    tmpl = opaque[0][2] if opaque else bands[-1][2]

    radius = max(4, int(band_h * 0.25))
    for idx, (y0, y1, colors, alphas) in enumerate(bands):
        head = has_header and idx == 0
        solid = max(a for a in alphas if a) > 250
        src = colors if (solid or head) else tmpl
        alpha = rounded_alpha(w, h, y0, y1, radius, alphas)
        # 首尾各两行是描边和圆角抗锯齿，不含文字，保留原像素才不会有白边
        keep = 2 if (y1 - y0) > 12 else 1
        for i in range(keep, y1 - y0 + 1 - keep):
            arr[y0 + i, :, :3] = src[i].round()
            arr[y0 + i, :, 3] = alpha[y0 + i]

    font = ImageFont.truetype(FONT_PATH, 24, index=FONT_INDEX)
    header_color = (0, 62, 78, 255)
    light_bg = arr[bands[-1][0] + 1, w // 2, :3].mean() > 200
    body_fill = (196, 52, 34, 255) if light_bg else (255, 255, 255, 255)
    body_stroke = None if light_bg else (196, 62, 44, 255)
    stroke_w = 0 if light_bg else max(1, band_h // 20)

    for idx, (y0, y1, _c, _a) in enumerate(bands):
        if has_header and idx == 0:
            draw_text(arr, y0, y1, text, header_color, None, 0, font=font)
        else:
            draw_text(arr, y0, y1, text, body_fill, body_stroke, stroke_w, font=font)

    flat = Image.fromarray(arr.astype(np.uint8), "RGBA")
    cand = []
    b = io.BytesIO(); flat.save(b, "AVIF", quality=55, speed=4); cand.append(b.getvalue())
    b = io.BytesIO(); flat.save(b, "PNG", optimize=True); cand.append(b.getvalue())
    inner = min(cand, key=len)
    return wrap_sprt(inner, *sprite)


def main() -> None:
    pac_path = sys.argv[1]
    png_dir = sys.argv[2]
    out_dir = sys.argv[3] if len(sys.argv) > 3 else "ui_out"
    os.makedirs(out_dir, exist_ok=True)
    header, entries = read_pac(pac_path)

    changed = []
    new_entries = []
    orig_by_name = {name: blob for name, blob in entries}
    for name, blob in entries:
        key = name.upper()
        text = STRINGS.get(key)
        if text is None or blob[:2] != b"GE":
            new_entries.append((name, blob))
            continue
        src_png = os.path.join(png_dir, name + ".png")
        if not os.path.isfile(src_png):
            new_entries.append((name, blob))
            continue
        with Image.open(src_png) as probe:
            w, h = probe.size
        if (w, h) not in LAYOUTS:
            print(f"[skip] {name}: 未登记布局 {w}x{h}")
            new_entries.append((name, blob))
            continue
        ge = dict(orig_by_name)[name] if name in orig_by_name else blob
        sprite = (0, 0, 0, 0)
        if ge[:2] == b"GE" and len(ge) >= 0x1C:
            ox = struct.unpack_from("<i", ge, 0x04)[0]
            oy = struct.unpack_from("<i", ge, 0x08)[0]
            cw = struct.unpack_from("<I", ge, 0x14)[0]
            ch = struct.unpack_from("<I", ge, 0x18)[0]
            sprite = (ox, oy, max(1, cw), max(1, ch))
        png = rebuild_button_png(open(src_png, "rb").read(), text, sprite)
        with Image.open(src_png) as probe:
            preview = probe.convert("RGBA")
        preview.save(os.path.join(out_dir, name + ".png"))
        new_entries.append((name, png))
        changed.append(name)

    # 设置界面主背景：text_to_utf8 之外的图内文字由 base_cn.py 生成
    base_src = os.environ.get("SYS_BASE_CN")
    if base_src and os.path.isfile(base_src):
        blob = open(base_src, "rb").read()
        b = io.BytesIO(); Image.open(base_src).save(b, "AVIF", quality=60, speed=4)
        avif = b.getvalue()
        blob = min([blob, avif], key=len)
        for i, (name, old) in enumerate(new_entries):
            if name.upper() == "SYS_BASE.PGD":
                w, h = Image.open(base_src).size
                blob = wrap_sprt(blob, 0, 0, w, h)
                new_entries[i] = (name, blob)
                changed.append(name + " (SYS_BASE)")
                print(f"[ui] SYS_BASE -> AVIF {len(avif)} B")
                break

    print(f"[ui] 重绘 {len(changed)} 张")
    for n in changed:
        print("   ", n)

    # 重建 pac：条目名与顺序不变，仅替换数据内容
    cursor = HEADER + ENTRY * len(new_entries)
    index = bytearray()
    body = bytearray()
    for name, blob in new_entries:
        raw = name.encode("latin1")[:31].ljust(32, b"\0")
        index += raw + struct.pack("<II", len(blob), cursor)
        body += blob
        cursor += len(blob)
    out_pac = os.path.join(out_dir, os.path.basename(pac_path))
    with open(out_pac, "wb") as fh:
        fh.write(header + bytes(index) + bytes(body))
    print(f"[ui] 写出 {out_pac}  {len(header) + len(index) + len(body)} 字节")


if __name__ == "__main__":
    main()
