#!/usr/bin/env python3
"""重压 SoftPAL `.pac` 包内的音频资源。

pac 结构（little endian）：
  0x000  "PAC " 魔数
  0x008  u32 条目数
  0x804  索引区，每条 40 字节：name[32] + u32 size + u32 offset
  数据区紧接索引之后，offset 为绝对文件偏移

只替换条目负载，条目名与顺序保持不变，因此脚本侧任何按名字/序号的查找都不受影响。
重编码失败（或产出反而更大）的条目原样保留。
"""

from __future__ import annotations

import argparse
import concurrent.futures
import os
import shutil
import struct
import subprocess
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
    return count, entries


def build(count: int, entries, blobs, header: bytes, out_path: str) -> None:
    cursor = HEADER + ENTRY * count
    index = bytearray()
    body = bytearray()
    for (name, _size, _off), blob in zip(entries, blobs):
        raw = name.encode("cp932", "replace")
        index += raw[:32].ljust(32, b"\0")
        index += struct.pack("<II", len(blob), cursor)
        body += blob
        cursor += len(blob)
    with open(out_path, "wb") as fh:
        fh.write(header[:HEADER])
        fh.write(index)
        fh.write(body)


def transcode(blob: bytes, args: list[str]) -> bytes | None:
    try:
        proc = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", "pipe:0", *args, "-f", "ogg", "pipe:1"],
            input=blob,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        return None
    if proc.returncode != 0 or len(proc.stdout) < 64:
        return None
    return proc.stdout


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("pac")
    ap.add_argument("--out", required=True)
    ap.add_argument("--backup-dir", required=True)
    ap.add_argument("--quality", type=int, default=1)
    ap.add_argument("--rate", type=int, default=22050)
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--ext", default=".ogg")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    data = open(args.pac, "rb").read()
    if data[:4] != b"PAC ":
        print(f"{args.pac}: not a PAC archive", file=sys.stderr)
        return 1
    header = data[:HEADER]
    count, entries = read_index(data)
    print(f"{os.path.basename(args.pac)}: {count} entries, {len(data)/1e6:.1f} MB")

    targets = [i for i, e in enumerate(entries) if e[0].lower().endswith(args.ext)]
    print(f"  audio entries: {len(targets)}")

    codec = ["-c:a", "libvorbis", "-q:a", str(args.quality), "-ar", str(args.rate)]

    def work(i: int):
        name, size, off = entries[i]
        blob = data[off : off + size]
        out = transcode(blob, codec)
        if out is None or len(out) >= size:
            return i, None
        return i, out

    blobs = [data[e[2] : e[2] + e[1]] for e in entries]
    done = 0
    saved = 0
    failed = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for i, out in pool.map(work, targets):
            done += 1
            if out is None:
                failed += 1
            else:
                saved += len(blobs[i]) - len(out)
                blobs[i] = out
            if done % 200 == 0:
                print(f"  {done}/{len(targets)}  saved={saved/1e6:.1f} MB  failed={failed}", flush=True)

    print(f"  done: saved {saved/1e6:.1f} MB, kept-original {failed}")
    if args.dry_run:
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
