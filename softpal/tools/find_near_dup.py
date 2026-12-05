#!/usr/bin/env python3
"""扫描全素材里的「几乎一样」的图片，用于判断是否值得去重。

做什么
------
1. 遍历所有 .pac，取出可直接解码的图片条目（裸 AVIF / PNG / JPEG / SPRT 内层）。
2. 每张算 64 位 dHash（抗缩放、抗轻微编码噪声）。
3. 按 Hamming 距离聚类，候选对再用 64×64 缩略图做逐像素复核，避免误报。
4. 输出 pairs.csv / groups.json 与缩览拼图。

刻意排除
--------
- AVFD / AVFP 差分条目：它们本身是补丁或蒙版，与 base 不可比。
- GE 容器、OggS、SPRT 内的非图片：引擎私有格式，Python 侧不解。

用法
----
  python3 tools/find_near_dup.py --game "<游戏目录>" --out /tmp/dup
"""

from __future__ import annotations

import argparse
import io
import json
import os
import struct
import sys
from collections import Counter, defaultdict

import numpy as np
from PIL import Image

HEADER = 0x804
ENTRY = 40


def read_entries(path: str):
    data = open(path, "rb").read()
    if data[:4] != b"PAC ":
        return []
    n = struct.unpack_from("<I", data, 8)[0]
    out = []
    for i in range(n):
        o = HEADER + ENTRY * i
        name = data[o : o + 32].split(b"\0")[0].decode("cp932", "replace")
        size, off = struct.unpack_from("<II", data, o + 32)
        out.append((name, data[off : off + size]))
    return out


def candidates(blob: bytes):
    """给出可能的图像字节；引擎私有格式（GE / ANI / MPG / Ogg）直接放弃。"""
    if blob[:4] in (b"AVFD", b"AVFP", b"OggS"):
        return None
    if blob[:4] == b"SPRT":
        return [blob[20:]] if len(blob) > 20 else None
    if blob[:4] == b"GE  ":
        return None
    return [blob]


def preview(img: Image.Image, n: int = 128) -> Image.Image:
    """预缩略图，供拼图使用；不保留原图以控制内存。"""
    bg = Image.new("RGB", img.size, (96, 96, 96))
    if img.mode in ("RGBA", "LA"):
        bg.paste(img.convert("RGBA"), (0, 0), img.convert("RGBA"))
    else:
        bg.paste(img.convert("RGB"), (0, 0))
    t = bg.copy()
    t.thumbnail((n, n), Image.LANCZOS)
    return t


def dhash(img: Image.Image, size: int = 8) -> int:
    g = img.convert("L").resize((size + 1, size), Image.LANCZOS)
    a = np.asarray(g, dtype=np.int16)
    bits = (a[:, 1:] > a[:, :-1]).flatten()
    out = 0
    for b in bits:
        out = (out << 1) | int(b)
    return out


def thumb(img: Image.Image, n: int = 64) -> np.ndarray:
    """缩到 n×n 并铺在中灰上，避免透明区主导差异。"""
    bg = Image.new("RGB", img.size, (96, 96, 96))
    if img.mode in ("RGBA", "LA"):
        bg.paste(img.convert("RGBA"), (0, 0), img.convert("RGBA"))
    else:
        bg.paste(img.convert("RGB"), (0, 0))
    return np.asarray(bg.resize((n, n), Image.LANCZOS), dtype=np.int16)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--game", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--hamming", type=int, default=4)
    ap.add_argument("--max-diff-pct", type=float, default=1.5, help="像素差>8 的比例上限(%%)")
    ap.add_argument("--limit-pac", default="", help="只扫这些 pac，逗号分隔")
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    only = {p.strip() for p in args.limit_pac.split(",") if p.strip()}
    items = []
    skipped = defaultdict(int)
    for fn in sorted(os.listdir(args.game)):
        if not fn.endswith(".pac"):
            continue
        pac = fn[:-4]
        if only and pac not in only:
            continue
        for name, blob in read_entries(os.path.join(args.game, fn)):
            cands = candidates(blob)
            if cands is None:
                key = blob[:4].hex() if len(blob) >= 4 else "short"
                skipped[key] += 1
                continue
            im = None
            for data in cands:
                try:
                    im = Image.open(io.BytesIO(data))
                    im.load()
                    break
                except Exception:  # noqa: BLE001
                    im = None
            if im is None:
                skipped["decode-fail"] += 1
                continue
            items.append(
                {
                    "pac": pac,
                    "name": name,
                    "size": len(blob),
                    "w": im.width,
                    "h": im.height,
                    "hash": dhash(im),
                    "thumb": thumb(im),
                    "preview": preview(im),
                }
            )
            im.close()
        print(f"  {pac}: 累计 {len(items)} 张可解码", file=sys.stderr)

    print(
        "可解码图片 "
        + str(len(items))
        + " 张；跳过 "
        + ", ".join(f"{k}={v}" for k, v in Counter(skipped).most_common(6))
    )

    n = len(items)
    hashes = np.array([it["hash"] for it in items], dtype=np.uint64)
    sizes = np.array([[it["w"], it["h"]] for it in items], dtype=np.int32)

    pairs = []
    for i in range(n):
        # 只用同尺寸比较，先降候选量
        same = np.where((sizes[:, 0] == sizes[i, 0]) & (sizes[:, 1] == sizes[i, 1]))[0]
        same = same[same > i]
        if same.size == 0:
            continue
        xor = hashes[same] ^ hashes[i]
        ham = np.array([bin(int(v)).count("1") for v in xor], dtype=np.int16)
        for j, hd in zip(same[ham <= args.hamming], ham[ham <= args.hamming]):
            d = np.abs(items[i]["thumb"].astype(np.int16) - items[j]["thumb"].astype(np.int16))
            pct = float((d.max(axis=2) > 8).mean() * 100)
            if pct <= args.max_diff_pct:
                pairs.append((i, int(j), int(hd), pct, float(d.mean())))

    exact = [(i, j, hd, p, m) for i, j, hd, p, m in pairs if p == 0.0]
    near = sorted([p for p in pairs if p[3] > 0.0], key=lambda t: -t[1])[:0] + sorted(
        [p for p in pairs if p[3] > 0.0], key=lambda t: t[3]
    )

    # 并查集分组
    parent = list(range(n))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for i, j, *_ in pairs:
        a, b = find(i), find(j)
        if a != b:
            parent[a] = b
    groups = defaultdict(list)
    for i in range(n):
        if any(i in (p[0], p[1]) for p in pairs):
            groups[find(i)].append(i)
    grouped = [sorted(v) for v in groups.values() if len(v) > 1]
    grouped.sort(key=lambda v: -sum(items[k]["size"] for k in v))

    wasted = sum(sum(items[k]["size"] for k in g) - max(items[k]["size"] for k in g) for g in grouped)
    with open(os.path.join(args.out, "pairs.csv"), "w") as fh:
        fh.write("pacA,nameA,MBA,pacB,nameB,MBB,hamming,diff_pct,mean_abs\n")
        for i, j, hd, pct, mean in sorted(pairs, key=lambda t: t[3]):
            a, b = items[i], items[j]
            fh.write(
                f"{a['pac']},{a['name']},{a['size']/1048576:.3f},{b['pac']},{b['name']},"
                f"{b['size']/1048576:.3f},{hd},{pct:.3f},{mean:.2f}\n"
            )
    with open(os.path.join(args.out, "groups.json"), "w") as fh:
        json.dump(
            [
                [
                    {"pac": items[k]["pac"], "name": items[k]["name"], "size": items[k]["size"],
                     "w": items[k]["w"], "h": items[k]["h"]}
                    for k in g
                ]
                for g in grouped
            ],
            fh,
            ensure_ascii=False,
            indent=1,
        )

    print(f"候选对 {len(pairs)}（完全一致 {len(exact)}）；分组 {len(grouped)} 组")
    print(f"若每组只留最大一张，可省 {wasted/1048576:.2f} MB")

    # 缩览拼图（前 24 组）
    if grouped:
        cell = 120
        cols = 6
        show = grouped[:24]
        W = cols * cell
        H = len(show) * (cell + 18)
        sheet = Image.new("RGB", (W, H), (18, 18, 22))
        from PIL import ImageDraw, ImageFont

        try:
            font = ImageFont.truetype("/System/Library/Fonts/Supplemental/Songti.ttc", 12)
        except OSError:
            font = ImageFont.load_default()
        d = ImageDraw.Draw(sheet)
        for gi, g in enumerate(show):
            y = gi * (cell + 18)
            for k, idx in enumerate(g[:cols]):
                it = items[idx]
                t = it["preview"].copy()
                t.thumbnail((cell - 8, cell - 8), Image.LANCZOS)
                x = k * cell + 4
                sheet.paste(t, (x, y + 16))
                d.text((x, y + 2), f"{it['pac']}:{it['name'][:10]} {it['size']//1024}K",
                       fill=(200, 200, 210), font=font)
        sheet.save(os.path.join(args.out, "near_dup_sheet.png"))
        print(f"缩览：{args.out}/near_dup_sheet.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
