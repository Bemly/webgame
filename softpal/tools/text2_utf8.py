#!/usr/bin/env python3
"""把明文 TEXT.DAT(SJIS 或 GBK)转成引擎 utf8 路径所需的两个文件。

明文结构(解密后):
    [0x00] "$TEXT_LIST__N%" + \\0 填充到 16 字节
    [0x10] text[0] + \\0
    之后每条: (u32 id, 从 1 递增) + text[id] + \\0

输出:
    <out>/TEXT.DAT.utf8          同结构,文本转 UTF-8
    <out>/TEXT.DAT.offsets       (u32 原版偏移, u32 utf8 偏移) × N,无头
SCRIPT.SRC 以原版字节偏移引用文本;引擎(0012)按 offsets 表把旧偏移
翻译到 utf8 版的新偏移。

用法:
  python3 tools/text2_utf8.py <明文TEXT.DAT> <sjis|gbk> --out <目录> [--name 后缀]
"""
import struct, sys, os, argparse


def parse_table(data: bytes, encoding: str):
    """返回 (header 字节, text_bytes 列表[原版字节], 每条在原版里的起始偏移)。"""
    import re
    m = re.match(rb"[\$_]?TEXT_LIST__\d+%", data)
    if not m:
        raise SystemExit(f"不像 TEXT.DAT 明文(头 {data[:16]!r})")
    pos = m.end()
    while pos < len(data) and data[pos] == 0:
        pos += 1  # 头的 \0 填充
    header = data[:pos]
    texts = []
    starts = []
    # 第一条:头填充后直接是文本
    end0 = data.find(b"\0", pos)
    if end0 < 0:
        raise SystemExit("找不到第一条文本结尾")
    texts.append(data[pos:end0])
    starts.append(pos)
    pos = end0 + 1
    rid = 1
    while pos + 4 <= len(data):
        rid_bytes = data[pos : pos + 4]
        got = struct.unpack("<I", rid_bytes)[0]
        if got != rid:
            # 不是递增 id:可能是结尾填充或格式异常,停在已解析内容
            break
        pos += 4
        end = data.find(b"\0", pos)
        if end < 0:
            break
        texts.append(data[pos:end])
        starts.append(pos)
        pos = end + 1
        rid += 1
    return header, texts, starts, rid


def build_utf8(header: bytes, texts, encoding: str):
    """按 utf8 重建;返回 (utf8 字节流, 每条 utf8 起始偏移, utf8 字符串列表)。"""
    out = bytearray(header)
    starts = []
    strs = []
    for k, raw in enumerate(texts):
        starts.append(len(out))
        enc = "gb18030" if encoding == "gbk" else encoding
        s = raw.decode(enc, errors="strict")
        strs.append(s)
        out += s.encode("utf-8")
        out += b"\0"
        if k + 1 < len(texts):
            out += struct.pack("<I", k + 1)
    return bytes(out), starts, strs


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("encoding", choices=["sjis", "gbk", "gb18030"])
    ap.add_argument("--out", required=True)
    ap.add_argument("--name", default="", help="输出文件后缀,如 .sakura")
    a = ap.parse_args()

    data = open(a.src, "rb").read()
    header, texts, starts, rid_max = parse_table(data, a.encoding)
    utf8_blob, utf8_starts, strs = build_utf8(header, texts, a.encoding)

    n = len(texts)
    off = bytearray()
    for o, u in zip(starts, utf8_starts):
        off += struct.pack("<II", o, u)

    os.makedirs(a.out, exist_ok=True)
    suffix = a.name
    p1 = os.path.join(a.out, f"TEXT.DAT.utf8{suffix}")
    p2 = os.path.join(a.out, f"TEXT.DAT.offsets{suffix}")
    open(p1, "wb").write(utf8_blob)
    open(p2, "wb").write(bytes(off))

    han = sum(1 for s in strs if any("\u4e00" <= c <= "\u9fff" for c in s))
    kana = sum(1 for s in strs if any("\u3040" <= c <= "\u30ff" for c in s))
    print(f"{os.path.basename(a.src)}: {n} 条文本 (id 到 {rid_max-1}), "
          f"原版 {len(data):,}B -> utf8 {len(utf8_blob):,}B, offsets {n*8:,}B")
    print(f"   含汉字段 {han}, 含假名段 {kana}")
    # 样例
    for s in strs:
        if len(s) >= 12:
            print("   样例:", s[:60].replace("\n", " "))
            break


if __name__ == "__main__":
    main()
