#!/usr/bin/env python3
"""把 pgd-export-rgba 导出的 RGBA 编码成 AVIF（q60 / alpha 80），逐图取更小者。

判定规则：AVIF 字节数 < 当前条目字节数才替换；否则保留原条目。
被任何**未替换** PGD3 引用的 base 条目强制保留原字节（差分解码要求 base 逐字节一致）。
"""

from __future__ import annotations

import argparse
import concurrent.futures
import io
import os
import struct
import sys

from PIL import Image

HEADER = 0x804
ENTRY = 40


def read_entries(data: bytes):
    count = struct.unpack_from("<I", data, 8)[0]
    out = []
    for i in range(count):
        off = HEADER + ENTRY * i
        name = data[off : off + 32].split(b"\0")[0].decode("cp932", "replace")
        size, data_off = struct.unpack_from("<II", data, off + 32)
        out.append([name, size, data_off, data[data_off : data_off + size]])
    return out


def build(count, kept, header):
    cursor = HEADER + ENTRY * count
    index = bytearray()
    body = bytearray()
    for name, blob in kept:
        raw = name.encode("cp932", "replace")[:32].ljust(32, b"\0")
        index += raw
        index += struct.pack("<II", len(blob), cursor)
        body += blob
        cursor += len(blob)
    return bytes(header) + bytes(index) + bytes(body)


AVIF_SPEED = 6


def encode_one(args):
    pac, name, w, h, alpha, entry_size, raw_path = args
    try:
        cache = raw_path[:-4] + ".avif"
        if os.path.exists(cache):
            avif = open(cache, "rb").read()
            if len(avif) < entry_size:
                return (pac, name, len(avif), entry_size - len(avif), avif)
            return (pac, name, None, 0, None)
        buf = open(raw_path, "rb").read()
        if buf[:4] != b"RAW1" or len(buf) < 12:
            return None
        w2, h2 = struct.unpack_from("<II", buf, 4)
        rgba = buf[12:]
        im = Image.frombuffer("RGBA", (w2, h2), rgba, "raw", "RGBA", 0, 1)
        out = io.BytesIO()
        if alpha:
            im.save(out, "AVIF", quality=60, alpha_quality=80, speed=AVIF_SPEED)
        else:
            im.convert("RGB").save(out, "AVIF", quality=60, speed=AVIF_SPEED)
        avif = out.getvalue()
        try:
            with open(cache, "wb") as fh:
                fh.write(avif)
        except OSError:
            pass
        if len(avif) < entry_size:
            return (pac, name, len(avif), entry_size - len(avif), avif)
        return (pac, name, None, 0, None)
    except Exception as exc:  # noqa: BLE001
        return (pac, name, None, 0, None, str(exc))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--work", default="_avif_work")
    ap.add_argument("--backup-dir", default="_windows_only/orig_pac")
    ap.add_argument("--jobs", type=int, default=6)
    ap.add_argument("--speed", type=int, default=6)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    global AVIF_SPEED
    AVIF_SPEED = args.speed

    work_dir = os.path.join(args.root, args.work)
    raw_dir = os.path.join(work_dir, "raw")

    # 1. 读 tsv，收集待编码任务
    tasks = []
    skipped_small = 0
    for line in open(os.path.join(work_dir, "index.tsv"), encoding="utf-8"):
        parts = line.rstrip("\n").split("\t")
        if len(parts) < 8:
            continue
        pac, name, w, h, alpha, raw_size, entry_size, kind = parts
        if w == "0":
            skipped_small += 1
            continue
        raw_path = os.path.join(raw_dir, f"{pac}__{name}.raw")
        tasks.append((pac, name, int(w), int(h), alpha == "1", int(entry_size), raw_path))
    print(f"decode candidates: {len(tasks)} (skipped small/other: {skipped_small})")

    # 2. 并行编码
    replace: dict[tuple[str, str], bytes] = {}
    stats: dict[str, list[int]] = {}
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as pool:
        for res in pool.map(encode_one, tasks):
            done += 1
            if res is None:
                continue
            pac, name, avif_size, saved, blob = (res + (None,) * 5)[:5]
            if blob is not None:
                replace[(pac, name)] = blob
                st = stats.setdefault(pac, [0, 0, 0])
                st[0] += 1
                st[1] += saved
            if done % 500 == 0:
                total = sum(v[1] for v in stats.values())
                print(f"  {done}/{len(tasks)}  replaced={sum(v[0] for v in stats.values())}  saved={total/1e6:.1f} MB", flush=True)

    total_saved = sum(v[1] for v in stats.values())
    print("\n各 pac 替换统计:")
    for pac, (n, saved, _) in sorted(stats.items()):
        print(f"  {pac:<10} {n:>5} replaced, saved {saved/1e6:>7.1f} MB")
    print(f"total saved: {total_saved/1e6:.1f} MB")

    # 3. base 保护：未替换的 PGD3 引用的 base 保留（XOR 差分要求 base 逐字节一致）
    all_entries: dict[str, list[tuple[str, str]]] = {}
    for pac_file in sorted(os.listdir(args.root)):
        if not pac_file.lower().endswith(".pac"):
            continue
        data = open(os.path.join(args.root, pac_file), "rb").read()
        if data[:4] != b"PAC ":
            continue
        pstem = pac_file[:-4]
        for name, _size, _off, _blob in read_entries(data):
            all_entries.setdefault(name.lower(), []).append((pstem, name))

    base_pins: set[tuple[str, str]] = set()
    for pac_file in sorted(os.listdir(args.root)):
        if not pac_file.lower().endswith(".pac"):
            continue
        data = open(os.path.join(args.root, pac_file), "rb").read()
        if data[:4] != b"PAC ":
            continue
        pac_stem = pac_file[:-4]
        for name, _size, _off, blob in read_entries(data):
            if blob[:4] != b"PGD3" or (pac_stem, name) in replace:
                continue
            base = blob[0x0E:0x30].split(b"\0")[0].decode("latin1", "replace").strip().lower()
            for hit in all_entries.get(base, []):
                base_pins.add(hit)
    if base_pins:
        print(f"\nbase 保护: {len(base_pins)} 个条目因仍被差分引用而保留")
        for pac, name in sorted(base_pins):
            replace.pop((pac, name), None)

    if args.dry_run:
        return 0

    # 4. 重建 pac
    for pac_file in sorted(os.listdir(args.root)):
        if not pac_file.lower().endswith(".pac"):
            continue
        pac_stem = pac_file[:-4]
        pacs_replace = {n: b for (p, n), b in replace.items() if p == pac_stem}
        if not pacs_replace:
            continue
        path = os.path.join(args.root, pac_file)
        data = open(path, "rb").read()
        header = bytearray(data[:HEADER])
        entries = read_entries(data)
        kept = []
        for name, size, off, blob in entries:
            kept.append((name, pacs_replace.get(name, blob)))
        backup = os.path.join(args.root, args.backup_dir, pac_file)
        os.makedirs(os.path.dirname(backup), exist_ok=True)
        if not os.path.exists(backup):
            open(backup, "wb").write(data)
            print(f"backup {pac_file} -> {backup}")
        struct.pack_into("<I", header, 8, len(kept))
        out = build(len(kept), kept, header)
        tmp = path + ".tmp"
        open(tmp, "wb").write(out)
        os.replace(tmp, path)
        print(f"wrote {path}: {os.path.getsize(path)/1e6:.1f} MB (was {len(data)/1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
