#!/usr/bin/env python3
"""把 pac 内嵌位图（BMP / TGA）重编码成 PNG，条目名与顺序不变。

pal-vm 的 `decode_image` 按 magic 嗅探格式，所以内容换成 PNG 后即使扩展名
仍然是 .BMP/.TGA 也能正确解码，脚本侧不需要任何改动。
PIL 读不了或 PNG 反而更大的条目原样保留。
"""

from __future__ import annotations

import argparse
import io
import os
import shutil
import struct
import sys

from PIL import Image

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
    return count, entries


def build(count, entries, blobs, header, out_path):
    cursor = HEADER + ENTRY * count
    index = bytearray()
    body = bytearray()
    for (name, _s, _o), blob in zip(entries, blobs):
        index += name.encode("cp932", "replace")[:32].ljust(32, b"\0")
        index += struct.pack("<II", len(blob), cursor)
        body += blob
        cursor += len(blob)
    with open(out_path, "wb") as fh:
        fh.write(header[:HEADER])
        fh.write(index)
        fh.write(body)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pac")
    ap.add_argument("--out", required=True)
    ap.add_argument("--backup-dir", required=True)
    ap.add_argument("--exts", default=".bmp,.tga")
    ap.add_argument("--optimize", action="store_true", default=True)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    data = open(args.pac, "rb").read()
    if data[:4] != b"PAC ":
        print(f"{args.pac}: not a PAC archive", file=sys.stderr)
        return 1
    header = data[:HEADER]
    count, entries = read_index(data)
    blobs = [data[e[2] : e[2] + e[1]] for e in entries]
    exts = tuple(x.strip().lower() for x in args.exts.split(","))

    before = sum(e[1] for e in entries)
    converted = 0
    saved = 0
    failed = 0
    for i, (name, size, _off) in enumerate(entries):
        if not name.lower().endswith(exts):
            continue
        blob = blobs[i]
        try:
            im = Image.open(io.BytesIO(blob))
            im.load()
            rgba = im.convert("RGBA")
            buf = io.BytesIO()
            rgba.save(buf, "PNG", optimize=True, compress_level=9)
            out = buf.getvalue()
        except Exception as exc:  # noqa: BLE001
            failed += 1
            print(f"  skip {name}: {exc}")
            continue
        if len(out) >= size:
            continue
        saved += size - len(out)
        blobs[i] = out
        converted += 1
        if converted <= 5:
            print(f"  {name}: {size} -> {len(out)} ({im.size} {im.mode})")

    print(f"{os.path.basename(args.pac)}: {converted} converted, {failed} failed, saved {saved/1e6:.1f} MB of {before/1e6:.1f} MB")
    if args.dry_run or converted == 0:
        return 0

    os.makedirs(args.backup_dir, exist_ok=True)
    backup = os.path.join(args.backup_dir, os.path.basename(args.pac))
    if not os.path.exists(backup):
        shutil.copy2(args.pac, backup)
        print(f"  backup -> {backup}")

    tmp = args.out + ".tmp"
    build(count, entries, blobs, header, tmp)
    os.replace(tmp, args.out)
    print(f"  wrote {args.out}: {os.path.getsize(args.out)/1e6:.1f} MB (was {len(data)/1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
