#!/usr/bin/env python3
"""扫描 pac：按条目 magic 分类统计（大小/数量）。"""
import struct, sys, os
from collections import defaultdict

HEADER = 0x804
ENTRY = 40

def magic_kind(blob):
    if len(blob) < 24:
        return "tiny"
    if blob[:4] == b"PGD3":
        return "PGD3-diff"
    if blob[4:8] == b"ftyp":
        brand = blob[8:12]
        if brand in (b"avif", b"avis"):
            return "AVIF" if brand == b"avif" else "AVIFS"
    if blob[:4] == b"OggS":
        return "OGG"
    if blob[:4] == b"RIFF":
        return blob[8:12].decode("latin1", "replace").strip() or "RIFF"
    if blob[:4] == b"PGD\x00" or blob[:3] == b"PGD":
        return "PGD0"
    if blob[:2] == b"BM":
        return "BMP"
    if blob[:3] == b"\x00\x00\x02":
        return "TGA-raw"
    if blob[:4] == b"\x89PNG":
        return "PNG"
    if blob[:2] in (b"\xff\xd8",):
        return "JPEG"
    if blob[:4] == b"AVFD":
        return "AVFD"
    if blob[0:3] == b"PAC":
        return "PAC?"
    return "other:" + blob[:4].hex()

def scan(path):
    data = open(path, "rb").read()
    count = struct.unpack_from("<I", data, 8)[0]
    stats = defaultdict(lambda: [0, 0])
    for i in range(count):
        off = HEADER + ENTRY * i
        if off + 40 > len(data):
            break
        size, data_off = struct.unpack_from("<II", data, off + 32)
        blob = data[data_off:data_off + size]
        kind = magic_kind(blob)
        stats[kind][0] += 1
        stats[kind][1] += size
    return count, stats, len(data)

if __name__ == "__main__":
    root = sys.argv[1]
    for name in sorted(os.listdir(root)):
        if not name.endswith(".pac"):
            continue
        path = os.path.join(root, name)
        count, stats, total = scan(path)
        print(f"\n== {name}  ({total/1e6:.1f} MB, {count} entries) ==")
        for kind, (n, size) in sorted(stats.items(), key=lambda kv: -kv[1][1]):
            print(f"   {kind:12s} x{n:5d}  {size/1e6:7.1f} MB")
