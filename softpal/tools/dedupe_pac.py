#!/usr/bin/env python3
"""去掉 secondary pac 里与 primary pac 同名且同内容的条目。

依据：ResourceManager::open 按 archive.dat 列出的顺序查找（st 在 st1 之前），
st1.pac 里被 st.pac 覆盖的同名条目永远不会被读到，物理删除即可。
"""

from __future__ import annotations

import argparse
import os
import shutil
import struct
import sys

HEADER = 0x804
ENTRY = 40


def read_index(data: bytes):
    count = struct.unpack_from("<I", data, 8)[0]
    entries = []
    for i in range(count):
        off = HEADER + ENTRY * i
        name = data[off : off + 32].split(b"\0")[0].decode("cp932", "replace")
        size, data_off = struct.unpack_from("<II", data, off + 32)
        entries.append([name, size, data_off])
    return entries


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--primary", required=True)
    ap.add_argument("--secondary", required=True)
    ap.add_argument("--backup-dir", required=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    pri = open(args.primary, "rb").read()
    if pri[:4] != b"PAC ":
        print("primary not a PAC", file=sys.stderr)
        return 1
    pri_names = {n.upper() for n, _, _ in read_index(pri)}

    sec_path = args.secondary
    data = open(sec_path, "rb").read()
    if data[:4] != b"PAC ":
        print("secondary not a PAC", file=sys.stderr)
        return 1
    header = bytearray(data[:HEADER])
    entries = read_index(data)

    kept = []
    removed = 0
    saved = 0
    for name, size, off in entries:
        if name.upper() in pri_names:
            blob = data[off : off + size]
            pri_blob = None
            # 与 primary 中同名条目逐字节比对，只有完全相同才删
            for pn, ps, po in read_index(pri):
                if pn.upper() == name.upper():
                    pri_blob = pri[po : po + ps]
                    break
            if pri_blob == blob:
                removed += 1
                saved += size
                continue
        kept.append((name, size, data[off : off + size]))

    print(
        f"{os.path.basename(sec_path)}: {len(entries)} entries, "
        f"remove {removed} shadowed duplicates (save {saved/1e6:.1f} MB), keep {len(kept)}"
    )
    if args.dry_run or removed == 0:
        return 0

    os.makedirs(args.backup_dir, exist_ok=True)
    backup = os.path.join(args.backup_dir, os.path.basename(sec_path))
    if not os.path.exists(backup):
        shutil.copy2(sec_path, backup)
        print(f"  backup -> {backup}")

    struct.pack_into("<I", header, 8, len(kept))
    cursor = HEADER + ENTRY * len(kept)
    index = bytearray()
    body = bytearray()
    for name, size, blob in kept:
        raw = name.encode("cp932", "replace")[:32].ljust(32, b"\0")
        index += raw
        index += struct.pack("<II", len(blob), cursor)
        body += blob
        cursor += len(blob)
    tmp = sec_path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(header)
        fh.write(index)
        fh.write(body)
    os.replace(tmp, sec_path)
    print(f"  wrote {sec_path}: {os.path.getsize(sec_path)/1e6:.1f} MB (was {len(data)/1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
