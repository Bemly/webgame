#!/usr/bin/env python3
"""把 pac 里被替换成宿主图（AVIF/PNG）的条目统一包上 SPRT 容器，
sprite 元数据（摆放偏移 / cell 尺寸）从一份未经修改的原始 pac 里按条目名取。

PGD 头里的 offset/cell 是引擎摆放 sprite 与切片状态的依据，位图替换后丢失
会导致整张 sprite 画在 (0,0)、状态帧全部叠出、点击热区错位。

用法: fix_sprite_meta.py <原始pac> <现pac> <输出pac>
"""
from __future__ import annotations

import struct
import sys

HEADER = 0x804
ENTRY = 40


def read_entries(path: str) -> tuple[bytes, list[tuple[str, bytes]]]:
    data = open(path, "rb").read()
    count = struct.unpack_from("<I", data, 8)[0]
    entries = []
    for i in range(count):
        off = HEADER + ENTRY * i
        name = data[off:off + 32].split(b"\0")[0].decode("latin1")
        size, doff = struct.unpack_from("<II", data, off + 32)
        entries.append((name, data[doff:doff + size]))
    return data[:HEADER], entries


def main() -> None:
    orig_path, cur_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
    _, orig = read_entries(orig_path)
    header, cur = read_entries(cur_path)
    meta = {name: blob for name, blob in orig}

    wrapped = repaired = 0
    out_entries = []
    for name, blob in cur:
        key = name.upper()
        if blob[:4] == b"OggS" or blob[:2] == b"GE":
            out_entries.append((name, blob))
            continue
        src = meta.get(key)
        if src is None or src[:2] != b"GE" or len(src) < 0x1C:
            out_entries.append((name, blob))
            continue
        ox = struct.unpack_from("<i", src, 0x04)[0]
        oy = struct.unpack_from("<i", src, 0x08)[0]
        cw = max(1, struct.unpack_from("<I", src, 0x14)[0])
        ch = max(1, struct.unpack_from("<I", src, 0x18)[0])
        inner = blob[20:] if blob[:4] == b"SPRT" else blob
        out_entries.append((name, b"SPRT" + struct.pack("<iiII", ox, oy, cw, ch) + inner))
        wrapped += 1

    cursor = HEADER + ENTRY * len(out_entries)
    index = bytearray()
    body = bytearray()
    for name, blob in out_entries:
        index += name.encode("latin1")[:31].ljust(32, b"\0")
        index += struct.pack("<II", len(blob), cursor)
        body += blob
        cursor += len(blob)
    with open(out_path, "wb") as fh:
        fh.write(header + bytes(index) + bytes(body))
    print(f"[fix] SPRT 修复 {wrapped} 张，写出 {out_path} {cursor} 字节")


if __name__ == "__main__":
    main()
