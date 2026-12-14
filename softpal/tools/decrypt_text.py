#!/usr/bin/env python3
"""解密 `$`-头加密文件(TEXT.DAT 等),与引擎 pal-asset::decrypt 同算法。

payload(头 16 字节之后)按 4 字节块处理:
  chunk[0] = chunk[0].rotate_left(rotate & 7)   # rotate 从 4 起每块 +1
  value ^= 0x084D_F873 ^ 0xFF98_7DEE

用法:
  python3 tools/decrypt_text.py <in> [more...] --out-dir <目录>
输出: <out-dir>/<原文件名>.dec(保留原 $ 头 16 字节)
"""
import struct, sys, os

MASK1 = 0x084DF873
MASK2 = 0xFF987DEE


def decrypt_payload(data: bytes) -> bytes:
    out = bytearray(data)
    aligned = len(out) & ~3
    rotate = 4
    for k in range(0, aligned, 4):
        c0 = out[k]
        c0 = ((c0 << (rotate & 7)) | (c0 >> (8 - (rotate & 7)))) & 0xFF if rotate & 7 else c0
        out[k] = c0
        value = struct.unpack_from("<I", out, k)[0]
        value ^= MASK1 ^ MASK2
        struct.pack_into("<I", out, k, value & 0xFFFFFFFF)
        rotate += 1
    return bytes(out)


def looks_like_records(data: bytes) -> bool:
    if len(data) < 0x30:
        return False
    pos = 0x10
    for expected in range(8):
        if pos + 4 > len(data):
            return False
        rid = struct.unpack_from("<I", data, pos)[0]
        if rid != expected:
            return False
        ln = struct.unpack_from("<I", data, pos + 4)[0]
        pos += 8 + ln
        if pos > len(data):
            return False
    return True


def main():
    args = sys.argv[1:]
    out_dir = "."
    if "--out-dir" in args:
        i = args.index("--out-dir")
        out_dir = args[i + 1]
        args = args[:i] + args[i + 2:]
    os.makedirs(out_dir, exist_ok=True)
    for p in args:
        raw = open(p, "rb").read()
        if raw[:1] != b"$":
            print(f"{p}: 不带 $ 头,跳过")
            continue
        dec = decrypt_payload(raw[0x10:])
        cand = raw[:0x10] + dec
        ok = looks_like_records(cand)
        dst = os.path.join(out_dir, os.path.basename(p) + ".dec")
        open(dst, "wb").write(cand)
        print(f"{os.path.basename(p)}: {len(raw)} -> {len(cand)}  records_ok={ok}  -> {dst}")


if __name__ == "__main__":
    main()
