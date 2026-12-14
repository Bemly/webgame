"""Extract every file of BLACK SOULS' custom Game.rgss3a into loose files.

Layout (reverse engineered):
  0x00  "RGSSAD\0" ver=3  key0(u32)        K = key0*9+3 is the index mask
  0x0C  u32^K size of region 1   u32^K size of region 2   u32^K key of region 2
  0x18  records, each: nameLen^K, name (XOR K bytes cyclic), offset^K, size^K, key^K
        record k carries the data block of record k+1's name (anti-unpack shift);
        record 0's name lives in region 2.
  region 2: one data block (key from header)
  data blocks: standard RGSSAD v3 stream (4-byte LE XOR, key = key*7+3)

usage: python -I tools/bs_unpack.py <Game.rgss3a> <output folder> <manifest.json>

Entry names are taken from the archive, so every file is written to a path that
is checked to lie inside the output folder first.
"""
import json
import struct
import sys
from pathlib import Path

PNG_SIG = b"\x89PNG\r\n\x1a\n"
PNG_END = b"IEND\xaeB`\x82"


def decrypt(buf, key):
    n = len(buf)
    out = bytearray(n)
    k = key
    for o in range(0, n - 3, 4):
        struct.pack_into("<I", out, o, struct.unpack_from("<I", buf, o)[0] ^ k)
        k = (k * 7 + 3) & 0xFFFFFFFF
    rest = n & 3
    if rest:
        kb = struct.pack("<I", k)
        o = n - rest
        for i in range(rest):
            out[o + i] = buf[o + i] ^ kb[i]
    return bytes(out)


def decode_name(raw):
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp932")


def parse(data):
    def u32(o):
        return struct.unpack_from("<I", data, o)[0]

    assert data[:7] == b"RGSSAD\0" and data[7] == 3
    key0 = u32(8)
    K = (key0 * 9 + 3) & 0xFFFFFFFF
    kb = struct.pack("<I", K)
    s1 = u32(0x0C) ^ K
    s2 = u32(0x10) ^ K
    rkey = u32(0x14) ^ K
    recs = []
    pos = 0x18
    while True:
        n = u32(pos) ^ K
        if n == 0 or n > 512:
            break
        raw = bytes(c ^ kb[i % 4] for i, c in enumerate(data[pos + 4:pos + 4 + n]))
        if any(c < 0x20 for c in raw) or pos + 4 + n + 12 > len(data):
            break
        p = pos + 4 + n
        recs.append({"name": decode_name(raw).replace("\\", "/"),
                     "offset": u32(p) ^ K, "size": u32(p + 4) ^ K, "key": u32(p + 8) ^ K})
        pos = p + 12
    return K, s1, s2, rkey, recs, pos


def check(name, plain):
    low = name.lower()
    if low.endswith(".png"):
        return plain.startswith(PNG_SIG) and plain.endswith(PNG_END)
    if low.endswith((".jpg", ".jpeg")):
        return plain.startswith(b"\xff\xd8\xff") and plain.endswith(b"\xff\xd9")
    if low.endswith(".rvdata2"):
        return plain[:2] == b"\x04\x08"
    return True


def write_entry(out_dir, name, plain):
    """Write one decrypted entry to out_dir/name, which must stay inside out_dir."""
    root = Path(out_dir).resolve()
    path = (root / name).resolve()
    if not path.is_relative_to(root):
        raise SystemExit(f"entry would be written outside the output folder, refusing: {name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(plain)


def main(archive, out_dir):
    """Unpack into out_dir; returns the manifest (name, size and source of every entry)."""
    data = Path(archive).read_bytes()
    K, s1, s2, rkey, recs, end = parse(data)
    print(f"records={len(recs)} index_end=0x{end:X} region1={s1} region2={s2} region2key={rkey:#x} K={K:#x}")
    r2_stop = min(recs[0]["offset"], len(data))
    r2_start = r2_stop - s2
    print(f"region2 = 0x{r2_start:X}..0x{r2_stop:X}; bytes before: {data[r2_start - 8:r2_start].hex(' ')}")
    jobs = []  # (name, offset, size, key)
    for k in range(len(recs) - 1):
        r = recs[k]
        jobs.append((recs[k + 1]["name"], r["offset"], r["size"], r["key"]))
    # region 2 belongs to the first name
    r2 = decrypt(data[r2_start:r2_stop], rkey)
    first = recs[0]["name"]
    write_entry(out_dir, first, r2)
    print(f"region2 -> {first} ({len(r2)} bytes) head={r2[:12].hex(' ')} ok={check(first, r2)}")
    ok = bad = 0
    man = [{"name": first, "size": len(r2), "source": "region2"}]
    for name, off, size, key in jobs:
        plain = decrypt(data[off:off + size], key)
        write_entry(out_dir, name, plain)
        if check(name, plain):
            ok += 1
        else:
            bad += 1
            print(f"  BAD {name} key={key:#x} head={plain[:12].hex(' ')}")
        man.append({"name": name, "size": size, "source": "block", "key": key, "offset": off})
    print(f"files ok={ok} bad={bad} total={len(jobs) + 1}")
    return man


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    manifest = main(sys.argv[1], sys.argv[2])
    Path(sys.argv[3]).write_text(json.dumps(manifest, ensure_ascii=False, indent=0), encoding="utf-8")
