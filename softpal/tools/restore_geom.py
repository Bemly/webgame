#!/usr/bin/env python3
"""把被换成 PNG/AVIF 的图重新套上原始 sprite 几何（offset_x/y、cell_w/h）。

PGD3 头里 0x04/0x08 是摆放偏移，0x14/0x18 是 cell 尺寸；spot 图少了这两个值，
引擎会把整张 sheet 当成一帧画（人物只剩一角、按钮不见、动效错位）。

条目内容已经在当前 pac 里换成了 AVIF/AVFP/AVFD，所以几何必须从原始 pac 里按
条目名取，不能猜。

用法:
    restore_geom.py <原始pac> <当前pac> <输出pac> [--report]
"""
from __future__ import annotations

import struct
import sys

HEADER = 0x804
ENTRY = 40


def read_entries(path: str):
    data = open(path, "rb").read()
    count = struct.unpack_from("<I", data, 8)[0]
    header = data[: HEADER + ENTRY * count]
    entries = []
    for i in range(count):
        off = HEADER + ENTRY * i
        name = data[off : off + 32].split(b"\0")[0].decode("cp932", "replace")
        size, doff = struct.unpack_from("<II", data, off + 32)
        entries.append((name, data[doff : doff + size]))
    return header, entries


def geometry(blob: bytes):
    """返回 (ox, oy, cw, ch)，只认 PGD3(GE 压缩) / SPRT。"""
    if blob[:4] == b"SPRT" and len(blob) >= 20:
        ox, oy, cw, ch = struct.unpack_from("<iiII", blob, 4)
        return ox, oy, cw, ch
    if blob[:4] == b"GE \0" and len(blob) >= 0x1C:
        ox = struct.unpack_from("<i", blob, 0x04)[0]
        oy = struct.unpack_from("<i", blob, 0x08)[0]
        cw = max(1, struct.unpack_from("<I", blob, 0x14)[0])
        ch = max(1, struct.unpack_from("<I", blob, 0x18)[0])
        return ox, oy, cw, ch
    return None


def pdg3_base_name(blob: bytes) -> str | None:
    """PDG3 是「补丁差分」，自己没有摆放几何，几何一律继承 base。"""
    if blob[:4] != b"PGD3" or len(blob) < 0x30:
        return None
    raw = blob[0x0E:0x30]
    end = raw.find(b"\0")
    if end <= 0:
        return None
    return raw[:end].decode("cp932", "replace")


def resolve_geometry(name: str, table: dict, depth: int = 0):
    blob = table.get(name.upper())
    if blob is None or depth > 8:
        return None
    geom = geometry(blob)
    if geom is not None:
        return geom
    base = pdg3_base_name(blob)
    if base is None:
        return None
    key = base.upper()
    if key not in table:
        key = key if key.endswith((".PGD", ".BMP", ".TGA", ".PNG")) else key + ".PGD"
    return resolve_geometry(key, table, depth + 1)


def is_host_image(blob: bytes) -> bool:
    if blob[:4] in (b"\x89PNG",):
        return True
    if blob[:3] == b"\xff\xd8\xff":
        return True
    if blob[:2] == b"BM":
        return True
    if len(blob) > 12 and blob[4:12] in (b"ftypavif", b"ftypavis"):
        return True
    return False


def main() -> int:
    orig_path, cur_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
    report = "--report" in sys.argv

    _, orig = read_entries(orig_path)
    header, cur = read_entries(cur_path)
    table = {name.upper(): blob for name, blob in orig}
    meta = {}
    for name in table:
        geom = resolve_geometry(name, table)
        if geom:
            meta[name] = geom

    wrapped = fixed = same = 0
    diffs = []
    out_entries = []
    for name, blob in cur:
        key = name.upper()
        geom = meta.get(key)
        if geom is None:
            out_entries.append((name, blob))
            continue
        ox, oy, cw, ch = geom
        if blob[:4] == b"SPRT":
            old = struct.unpack_from("<iiII", blob, 4)
            inner = blob[20:]
            if not is_host_image(inner):
                out_entries.append((name, blob))
                continue
            if old == (ox, oy, cw, ch):
                same += 1
            else:
                fixed += 1
                if len(diffs) < 40:
                    diffs.append(f"  {name:30s} {old} -> {(ox, oy, cw, ch)}")
            out_entries.append((name, b"SPRT" + struct.pack("<iiII", ox, oy, cw, ch) + inner))
        elif is_host_image(blob):
            wrapped += 1
            if len(diffs) < 40:
                diffs.append(f"  {name:30s} wrap     -> {(ox, oy, cw, ch)}")
            out_entries.append((name, b"SPRT" + struct.pack("<iiII", ox, oy, cw, ch) + blob))
        else:
            out_entries.append((name, blob))

    # 头部 = 0x804 固定区 + 40*N 索引；索引本身已经写在 header 里，
    # 重写时必须只取 header[:0x804] 再接新索引，否则整份 pac 会多出一段
    # 40*N 的重复索引、所有条目后移（表现为按钮/底图全都不显示）。
    cursor = HEADER + ENTRY * len(out_entries)
    index = bytearray()
    body = bytearray()
    for name, blob in out_entries:
        raw = name.encode("cp932", "replace")[:31]
        index += raw.ljust(32, b"\0")
        index += struct.pack("<II", len(blob), cursor)
        body += blob
        cursor += len(blob)
    if len(index) != ENTRY * len(out_entries):
        raise SystemExit("index length mismatch")
    with open(out_path, "wb") as fh:
        fh.write(header[:HEADER] + bytes(index) + bytes(body))
    end = max((o + s for _, s, o in
               [(n, len(b), struct.unpack_from("<I", index, ENTRY * i + 36)[0])
                for i, (n, b) in enumerate(out_entries)]), default=0)
    if end != cursor:
        raise SystemExit(f"pac 自检失败: max_end={end} cursor={cursor}")

    print(f"[geom] {cur_path.split('/')[-1]}: 修正 {fixed}，补包 {wrapped}，已正确 {same}")
    if report or "--report" in sys.argv:
        for line in diffs:
            print(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
