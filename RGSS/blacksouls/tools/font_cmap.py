"""Read-only look at a TrueType/OpenType font: the names it declares and the
Unicode ranges its cmap actually covers.

mkxp-z selects glyphs through FreeType, which only reaches characters that are
mapped by a Unicode cmap subtable — a font can work fine on Windows and still
render as boxes on Android.

usage: python -I tools/font_cmap.py <font.ttf> [U+65B0 | 65B0 | 新游戏 ...]

Each extra argument names characters to check explicitly: a code point (with or
without the "U+") or a piece of text whose every character is checked.
"""
import struct
import sys
from pathlib import Path

RANGES = [
    ("ASCII / Latin-1", 0x0000, 0x00FF),
    ("General punctuation", 0x2000, 0x206F),
    ("CJK symbols & punctuation", 0x3000, 0x303F),
    ("Hiragana", 0x3040, 0x309F),
    ("Katakana", 0x30A0, 0x30FF),
    ("CJK unified ideographs", 0x4E00, 0x9FFF),
    ("Fullwidth forms", 0xFF00, 0xFFEF),
]


def read_name_table(data, off):
    fmt, count, str_off = struct.unpack(">HHH", data[off:off + 6])
    for i in range(count):
        pid, eid, lid, nid, length, pos = struct.unpack(">HHHHHH", data[off + 6 + 12 * i: off + 18 + 12 * i])
        if nid not in (1, 4, 6, 16):
            continue
        raw = data[off + str_off + pos: off + str_off + pos + length]
        if pid in (0, 3):
            raw = raw.decode("utf-16-be", "replace")
        else:
            raw = raw.decode("cp1252", "replace")
        print(f"  name id={nid} plat={pid}/{eid} lang=0x{lid:04x}: {raw}")


def cmap_format4(data, at):
    seg_x2 = struct.unpack(">H", data[at + 6:at + 8])[0]
    seg = seg_x2 // 2
    starts = struct.unpack(">%dH" % seg, data[at + 16 + seg_x2: at + 16 + 2 * seg_x2])
    ends = struct.unpack(">%dH" % seg, data[at + 14: at + 14 + seg_x2])
    deltas = struct.unpack(">%dh" % seg, data[at + 16 + 2 * seg_x2: at + 16 + 3 * seg_x2])
    rng_pos = at + 16 + 3 * seg_x2
    rngs = struct.unpack(">%dH" % seg, data[rng_pos: rng_pos + seg_x2])

    def glyph(cp):
        for i in range(seg):
            if starts[i] <= cp <= ends[i]:
                if rngs[i] == 0:
                    return (cp + deltas[i]) & 0xFFFF
                at_gi = rng_pos + 2 * i + rngs[i] + 2 * (cp - starts[i])
                gi = struct.unpack(">H", data[at_gi: at_gi + 2])[0]
                return (gi + deltas[i]) & 0xFFFF if gi else 0
        return 0

    return glyph, seg


def cmap_format12(data, at):
    groups = struct.unpack(">%dI" % (3 * struct.unpack(">I", data[at + 12:at + 16])[0]),
                           data[at + 16: at + 16 + 12 * struct.unpack(">I", data[at + 12:at + 16])[0]])
    spans = [(groups[i], groups[i + 1], groups[i + 2]) for i in range(0, len(groups), 3)]

    def glyph(cp):
        for start, end, first in spans:
            if start <= cp <= end:
                return first + (cp - start)
        return 0

    return glyph, len(spans)


def describe(glyph, detail):
    for label, lo, hi in RANGES:
        hit = sum(1 for cp in range(lo, hi + 1) if glyph(cp))
        print(f"    {label:<28} {hit:>5}/{hi - lo + 1}")
    if detail:
        print("    requested:", "  ".join(f"{ch}(U+{ord(ch):04X})={'ok' if glyph(ord(ch)) else 'MISSING'}"
                                         for ch in detail))


def requested(arg):
    """The characters an argument stands for: a code point or every character of a text."""
    text = arg[2:] if arg[:2].upper() == "U+" else arg
    if 2 <= len(text) <= 5 and all(c in "0123456789abcdef" for c in text.lower()):
        return [chr(int(text, 16))]
    return list(text)


def main():
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    data = Path(sys.argv[1]).read_bytes()
    print("sfnt tag:", data[:4], "| size:", len(data))
    num_tables = struct.unpack(">H", data[4:6])[0]
    tables = {}
    for i in range(num_tables):
        tag, _sum, off, length = struct.unpack(">4sIII", data[12 + 16 * i: 28 + 16 * i])
        tables[tag.decode("latin1")] = (off, length)
    print("tables:", " ".join(sorted(tables)))

    if "name" in tables:
        print("names:")
        read_name_table(data, tables["name"][0])

    detail = [ch for arg in sys.argv[2:] for ch in requested(arg)]

    if "cmap" not in tables:
        print("no cmap table")
        return
    base = tables["cmap"][0]
    subtables = [struct.unpack(">HHI", data[base + 4 + 8 * i: base + 12 + 8 * i])
                 for i in range(struct.unpack(">H", data[base + 2:base + 4])[0])]
    for pid, eid, offset in subtables:
        at = base + offset
        fmt = struct.unpack(">H", data[at:at + 2])[0]
        print(f"cmap subtable platform={pid} encoding={eid} format={fmt}")
        if fmt == 4 and pid in (0, 3):
            describe(cmap_format4(data, at)[0], detail)
        elif fmt == 12 and pid in (0, 3):
            describe(cmap_format12(data, at)[0], detail)


main()
