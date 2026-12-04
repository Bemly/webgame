#!/usr/bin/env python3
"""把瘦身 system.pac 里被 AVIF 化的条目替换回原始 GE 字节（保留 OGG 重编码）。

标题/UI 图被脚本每帧重绘，AVIF 在 wasm 下软解码 ~10ms/张，导致标题动画帧率崩溃；
GE(PGD) 是引擎原生格式，解码快一个数量级。条目名与顺序不变，bucket 表天然有效。
"""
import struct
import sys

HEADER = 0x804
ENTRY = 40


def read_entries(path):
    data = open(path, "rb").read()
    count = struct.unpack_from("<I", data, 8)[0]
    header = data[:HEADER]
    entries = []
    for i in range(count):
        off = HEADER + ENTRY * i
        name = data[off:off + 32].split(b"\0")[0]
        size, data_off = struct.unpack_from("<II", data, off + 32)
        entries.append([name, data[data_off:data_off + size]])
    return header, entries


def build(header, entries, out_path):
    count = len(entries)
    cursor = HEADER + ENTRY * count
    index = bytearray()
    body = bytearray()
    for name, blob in entries:
        index += name.ljust(32, b"\0")
        index += struct.pack("<II", len(blob), cursor)
        body += blob
        cursor += len(blob)
    out = bytearray(header)
    out[8:12] = struct.pack("<I", count)
    with open(out_path, "wb") as fh:
        fh.write(bytes(out))
        fh.write(bytes(index))
        fh.write(bytes(body))


def main():
    slim_path, orig_path, out_path = sys.argv[1], sys.argv[2], sys.argv[3]
    header, slim = read_entries(slim_path)
    _, orig = read_entries(orig_path)
    orig_by_name = {name: blob for name, blob in orig}

    replaced = kept = missing = 0
    for entry in slim:
        name, blob = entry
        is_avif = len(blob) >= 12 and blob[4:8] == b"ftyp"
        if is_avif:
            orig_blob = orig_by_name.get(name)
            if orig_blob is None:
                missing += 1
                continue
            entry[1] = orig_blob
            replaced += 1
        else:
            kept += 1

    build(header, slim, out_path)
    import os
    print(f"替换 AVIF→原始 GE: {replaced}, 保留重编码: {kept}, 缺失: {missing}")
    print(f"输出 {out_path}: {os.path.getsize(out_path)/1e6:.1f} MB")


if __name__ == "__main__":
    main()
