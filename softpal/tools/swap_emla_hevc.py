#!/usr/bin/env python3
"""把 em.pac 内 4 条 AVIFS 表情动画替换为 HEVC MP4 内容。

pac 结构：header 0x804 + 索引区（40B/条：name[32]+u32 size+u32 offset）+ 数据区。
条目名与顺序不变，只替换负载并紧凑重排数据区。
"""
import struct
import sys

PAC = "/Users/bemly/Downloads/転性魔王さまは勇者に勝てない！ AI汉化/転性魔王さまは勇者に勝てない！ AI汉化/転性魔王さまは勇者に勝てない！ AI汉化(内层)/em.pac"
NEW = {
    "EMLA003.MPG": "/tmp/emla_hevc_test/EMLA003.mp4",
    "EMLA007.MPG": "/tmp/emla_hevc_test/EMLA007.mp4",
    "EMLA013.MPG": "/tmp/emla_hevc_test/EMLA013.mp4",
    "EMLA020.MPG": "/tmp/emla_hevc_test/EMLA020.mp4",
}

data = open(PAC, "rb").read()
assert data[:4] == b"PAC "
header = bytearray(data[:0x804])
count = struct.unpack_from("<I", header, 8)[0]
entries = []
for i in range(count):
    off = 0x804 + i * 40
    name = data[off:off + 32].split(b"\x00")[0].decode()
    size, doff = struct.unpack_from("<II", data, off + 32)
    entries.append([name, size, doff])

blobs = {}
for name, size, doff in entries:
    blobs[name] = bytearray(data[doff:doff + size])

for name, path in NEW.items():
    blob = open(path, "rb").read()
    old = len(blobs[name])
    assert blob[4:8] == b"ftyp" and blob[8:12] == b"isom", f"{name}: not MP4"
    blobs[name] = bytearray(blob)
    print(f"{name}: {old} -> {len(blob)} bytes ({(1-len(blob)/old)*100:.0f}% saved)")

# 紧凑重排：数据区从 0x804 + count*40 开始
pos = 0x804 + count * 40
for i, entry in enumerate(entries):
    name, _, _ = entry
    blob = blobs[name]
    entry[1] = len(blob)
    entry[2] = pos
    pos += len(blob)

out = bytearray(pos)
out[:0x804] = header
for i, entry in enumerate(entries):
    name, size, doff = entry
    raw = name.encode("ascii")
    out[0x804 + i * 40:0x804 + i * 40 + 32] = raw.ljust(32, b"\x00")
    struct.pack_into("<II", out, 0x804 + i * 40 + 32, size, doff)
    out[doff:doff + size] = blobs[name]

backup = PAC + ".pre-hevc"
open(backup, "wb").write(data)
open(PAC, "wb").write(bytes(out))
print(f"\nem.pac: {len(data)} -> {len(out)} bytes ({(1-len(out)/len(data))*100:.0f}% saved)")
print(f"备份: {backup}")
