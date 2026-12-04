#!/usr/bin/env python3
"""SoftPAL PAC 容器工具：列目录 / 汇总 / 解包。

布局（与 crates/pal-asset/src/pac.rs 一致，全部小端）：
    0x000  "PAC " 魔数
    0x008  记录总数 u32（诊断用，实际遍历以桶表为准）
    0x00C  桶表 255 × 8B：first_record_index u32 + record_count u32
    0x804  记录表，每条 40B：key[32] + data_size u32 + data_offset u32
    之后   数据区：条目原始字节，**无压缩、无加密、无校验**

键：NLS 编码（本作为 Shift-JIS）的文件名，定长 32B 补 \\0；
    '/' 归一化为 '\\'，ASCII 字母统一大写（故查找不区分 ASCII 大小写）。

用法：
    pac_tool.py info  [pac ...]              # 不指定则汇总当前目录所有 .pac
    pac_tool.py list  <pac> [--limit N]
    pac_tool.py extract <pac> <name|all> <outdir>
"""
from __future__ import annotations

import argparse
import os
import struct
import sys

BUCKET_OFFSET = 0x0C
BUCKET_COUNT = 255
RECORD_BASE = 0x804
RECORD_SIZE = 40


def parse(path: str):
    with open(path, "rb") as fh:
        data = fh.read()
    if data[:4] != b"PAC ":
        raise SystemExit(f"{path}: 不是 PAC 文件（魔数 {data[:4]!r}）")
    count_hint = struct.unpack_from("<I", data, 8)[0]
    buckets = []
    for i in range(BUCKET_COUNT):
        first, n = struct.unpack_from("<II", data, BUCKET_OFFSET + i * 8)
        buckets.append((first, n))
    max_index = max((f + n) for f, n in buckets)
    # 置空/截断的 pac（如 2KB 空壳）桶表可能仍指向不存在的记录区：按文件实际容量截断
    fit = max(0, (len(data) - RECORD_BASE) // RECORD_SIZE)
    truncated = max_index > fit
    max_index = min(max_index, fit)
    records = []
    for i in range(max_index):
        off = RECORD_BASE + i * RECORD_SIZE
        key = data[off:off + 32]
        size, doff = struct.unpack_from("<II", data, off + 32)
        records.append((key.split(b"\x00")[0], size, doff))
    return data, count_hint, buckets, records, truncated


def name_of(key: bytes) -> str:
    return key.decode("cp932", "replace")


def magic_kind(blob: bytes) -> str:
    if blob[:4] == b"PGD3":
        return "PGD3"
    if blob[:4] == b"AVFD":
        return "AVFD差分"
    if blob[:4] == b"\x89PNG":
        return "PNG"
    if blob[:2] == b"\xff\xd8":
        return "JPEG"
    if blob[:4] == b"OggS":
        return "Ogg"
    if blob[:3] == b"ID3" or blob[:2] in (b"\xff\xfb", b"\xff\xf3"):
        return "MP3"
    if blob[:4] == b"RIFF":
        return "RIFF/WAV"
    if blob[4:8] == b"ftyp":
        brand = blob[8:12].decode("ascii", "replace")
        return f"ISOBMFF/{brand}"
    if blob[:4] == b"PAL ":
        return "PAC"
    if blob[:3] == b"\x00\x00\x01":
        return "MPEG-PS"
    return "raw"


def cmd_info(paths) -> None:
    print(f"{'pac':<14}{'条目':>7}{'数据字节':>13}{'文件字节':>13}{'开销':>9}  最大条目")
    tot_n = tot_data = tot_file = 0
    for p in paths:
        data, _, _, recs, trunc = parse(p)
        body = sum(r[1] for r in recs)
        biggest = max(recs, key=lambda r: r[1], default=(b"", 0, 0))
        ovh = len(data) - body
        flag = " *截断" if trunc else ""
        print(f"{os.path.basename(p):<14}{len(recs):>7}{body:>13,}{len(data):>13,}{ovh:>9,}  "
              f"{name_of(biggest[0])} ({biggest[1]:,}B){flag}")
        tot_n += len(recs); tot_data += body; tot_file += len(data)
    print(f"{'合计':<14}{tot_n:>7}{tot_data:>13,}{tot_file:>13,}{tot_file - tot_data:>9,}")


def cmd_list(path: str, limit: int | None) -> None:
    data, hint, _, recs, trunc = parse(path)
    print(f"{path}: {len(recs)} 条（头部计数 {hint}）{' [记录区被截断]' if trunc else ''}")
    print(f"{'#':>4}  {'名称':<24}{'大小':>10}{'偏移':>12}  类型")
    for i, (key, size, doff) in enumerate(recs[:limit]):
        kind = magic_kind(data[doff:doff + 16])
        print(f"{i:>4}  {name_of(key):<24}{size:>10,}{doff:>12,}  {kind}")
    if limit and len(recs) > limit:
        print(f"... 其余 {len(recs) - limit} 条省略")


def cmd_extract(path: str, want: str, outdir: str) -> None:
    data, _, _, recs, _ = parse(path)
    picked = 0
    for key, size, doff in recs:
        name = name_of(key)
        if want != "all" and name.upper() != want.upper():
            continue
        rel = name.replace("\\", "/").lstrip("/")
        dst = os.path.join(outdir, rel)
        os.makedirs(os.path.dirname(dst) or outdir, exist_ok=True)
        with open(dst, "wb") as fh:
            fh.write(data[doff:doff + size])
        print(f"{name} -> {dst} ({size:,}B, {magic_kind(data[doff:doff + 16])})")
        picked += 1
    if not picked:
        raise SystemExit(f"{path}: 没有匹配 {want!r} 的条目")


def main() -> None:
    ap = argparse.ArgumentParser(description="SoftPAL PAC 容器工具")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_info = sub.add_parser("info", help="汇总条目数/体积/开销")
    p_info.add_argument("pacs", nargs="*")
    p_list = sub.add_parser("list", help="列出条目")
    p_list.add_argument("pac")
    p_list.add_argument("--limit", type=int, default=40)
    p_ex = sub.add_parser("extract", help="解包单条或全部")
    p_ex.add_argument("pac")
    p_ex.add_argument("name")
    p_ex.add_argument("outdir")
    args = ap.parse_args()

    if args.cmd == "info":
        pacs = args.pacs or sorted(f for f in os.listdir(".") if f.lower().endswith(".pac"))
        if not pacs:
            raise SystemExit("当前目录没有 .pac")
        cmd_info(pacs)
    elif args.cmd == "list":
        cmd_list(args.pac, args.limit)
    else:
        cmd_extract(args.pac, args.name, args.outdir)


if __name__ == "__main__":
    sys.exit(main())
