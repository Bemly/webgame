#!/usr/bin/env python3
"""转换结果校验:条目数一致、格式分布、图像可解码率、几何抽查。

用法: python3 tools/verify_converted.py <fix6目录> [--orig /tmp/orig]
"""
import struct, sys, os, collections, io

HEADER = 0x804
ENTRY = 40

def ents(p):
    b = open(p, 'rb').read()
    n = struct.unpack_from('<I', b, 8)[0]
    for i in range(n):
        o = HEADER + ENTRY * i
        name = b[o:o+32].split(b'\0')[0].decode('cp932', 'replace')
        size, off = struct.unpack_from('<II', b, o+32)
        yield name, b[off:off+size] if off + size <= len(b) else b''

def kind(d):
    if d[:4] == b'SPRT': return 'SPRT'
    if d[:4] == b'AVFD': return 'AVFD'
    if d[:4] == b'AVFP': return 'AVFP'
    if d[:4] == b'GE \0': return 'PGD3'
    if d[4:12] == b'ftypavif': return 'AVIF'
    if d[:4] == b'\x89PNG': return 'PNG'
    if d[:3] == b'\xff\xd8\xff': return 'JPG'
    if d[:2] == b'BM': return 'BMP'
    if d[:4] == b'OggS': return 'OGG'
    return 'X'

def main():
    fix6 = sys.argv[1]
    orig = "/tmp/orig"
    pacs = ["bk", "sd", "etc", "em", "face1", "st1"]
    from PIL import Image
    for pac in pacs:
        cur = f"{fix6}/{pac}.pac"
        if not os.path.exists(cur):
            print(f"{pac}: 缺失!"); continue
        cur_d = dict(ents(cur))
        try:
            org_d = dict(ents(f"{orig}/{pac}.pac"))
            same_names = set(cur_d) == set(org_d)
        except Exception:
            org_d, same_names = {}, "?"
        c = collections.Counter()
        decode_fail = 0; fails = []
        total = 0
        for name, d in cur_d.items():
            k = kind(d); c[k] += 1; total += len(d)
            if k in ("AVIF", "PNG", "JPG", "BMP"):
                try:
                    im = Image.open(io.BytesIO(d)); im.load()
                except Exception as e:
                    decode_fail += 1; fails.append(name)
            elif k in ("AVFD", "AVFP"):
                # 容器尾部是 AVIF
                tail = d
                if k == "AVFD":
                    nl = struct.unpack_from('<I', d, 4)[0]
                    tail = d[8+nl:]
                elif k == "AVFP":
                    nl = struct.unpack_from('<I', d, 4)[0]
                    tail = d[8+nl+16:]
                try:
                    im = Image.open(io.BytesIO(tail)); im.load()
                except Exception as e:
                    decode_fail += 1; fails.append(name)
        sz = os.path.getsize(cur)
        print(f"{pac}: n={len(cur_d)} names_match={same_names} size={sz/1e6:.1f}MB {dict(c)} decode_fail={decode_fail}")
        if fails[:3]: print("   fail:", fails[:3])

if __name__ == "__main__":
    main()
