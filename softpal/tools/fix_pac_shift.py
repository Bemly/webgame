#!/usr/bin/env python3
"""修复 pac 索引写重导致的整体后移（每个条目 +40*N 字节）。

症状：条目数据和名字/尺寸对不上，解码出来的图变成花屏、透明或者干脆不画，
但脚本侧的点击热区还是好的（「能点、但看不见」）。

用法: fix_pac_shift.py <pac> [--check]
"""
from __future__ import annotations

import struct
import sys

HEADER = 0x804
ENTRY = 40
MAGICS = (
    b"GE \x00", b"GE ", b"PGD3", b"SPRT", b"AVFD", b"AVFP", b"OggS",
    b"\x89PNG", b"\xff\xd8\xff", b"BM",
)


def looks_valid(blob: bytes) -> bool:
    if any(blob.startswith(m) for m in MAGICS):
        return True
    return len(blob) > 12 and blob[4:12] in (b"ftypavif", b"ftypavis", b"ftypisom", b"ftypmp42")


def parse(data: bytes):
    n = struct.unpack_from("<I", data, 8)[0]
    entries = []
    for i in range(n):
        q = HEADER + ENTRY * i
        name = data[q : q + 32].split(b"\0")[0]
        size, off = struct.unpack_from("<II", data, q + 32)
        entries.append((name, size, off))
    return n, entries


def main() -> int:
    path = sys.argv[1]
    check = "--check" in sys.argv
    data = open(path, "rb").read()
    n, entries = parse(data)
    shift = 0
    if entries and entries[0][2] + entries[0][1] <= len(data):
        first_off, first_size, first_name = entries[0][2], entries[0][1], entries[0][0]
        head = data[first_off : first_off + first_size]
        # 身体开头如果是「第一张图的名字」，说明前面多塞了一份 40*N 的索引。
        name_dup = len(first_name) >= 4 and head.startswith(first_name[:4])
        if not looks_valid(head) and name_dup:
            shift = ENTRY * n
        elif not looks_valid(head):
            guess = ENTRY * n
            tail = data[first_off + guess : first_off + guess + first_size]
            if looks_valid(tail):
                shift = guess
    if check:
        print(f"[shift] {path.split('/')[-1]}: n={n} shift={shift} len={len(data)}")
        return 0
    if shift == 0:
        print(f"[shift] {path.split('/')[-1]}: 无需修复")
        return 0

    out_index = bytearray()
    out_body = bytearray()
    cursor = HEADER + ENTRY * n
    bad = 0
    for name, size, off in entries:
        blob = data[off + shift : off + shift + size]
        if len(blob) != size:
            bad += 1
        out_index += name[:31].ljust(32, b"\0")
        out_index += struct.pack("<II", len(blob), cursor)
        out_body += blob
        cursor += len(blob)
    fixed = data[:HEADER] + bytes(out_index) + bytes(out_body)
    open(path, "wb").write(fixed)
    print(f"[shift] {path.split('/')[-1]}: shift={shift} 修复 {n} 条，疑似坏块 {bad}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
