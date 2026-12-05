#!/usr/bin/env python3
"""把汉化版 TEXT.DAT 从「SJIS 字节 + 字体私用映射」转成真 UTF-8。

原理：汉化组把中文字形复制到 JIS 码位（如把「这」的字形拷到 U+61AB「憫」的位置），
字体 cmap 仍指向原码位，所以直接解码得到的是假名/日文汉字。

反查方式：alyce 字体里同一个轮廓会出现两次（真字码位 + 被占用的 JIS 码位）。
原文本字节必须是合法 Shift-JIS，而真字（简体中文）通常不在 JIS 范围内。
因此：同轮廓的两个码位里，取「不能编码为 Shift-JIS」的那个作为真字。

用法：
    python3 tools/text_to_utf8.py <游戏目录>

输出：
    <游戏目录>/data/TEXT.DAT.utf8     转换后的文本表（同名同结构）
    tools/text_utf8_map.json          映射表，供人工抽查
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import unicodedata
from collections import defaultdict

from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import TTFont

HEADER = 0x10


def find_font(root: str) -> str:
    for name in ("alyce20241129.ttf", "alyce.ttf"):
        path = os.path.join(root, name)
        if os.path.isfile(path):
            return path
    raise SystemExit(f"没找到汉化字体：{root}/alyce*.ttf")


def build_mapping(font_path: str) -> tuple[dict[int, int], dict[str, int]]:
    font = TTFont(font_path)
    glyph_set = font.getGlyphSet()
    cmap = font.getBestCmap()

    cache: dict[str, str | None] = {}

    def signature(name: str) -> str | None:
        if name in cache:
            return cache[name]
        pen = RecordingPen()
        glyph_set[name].draw(pen)
        value = hashlib.sha1(repr(pen.value).encode()).hexdigest() if pen.value else None
        cache[name] = value
        return value

    by_sig: dict[str, list[int]] = defaultdict(list)
    for cp, name in cmap.items():
        sig = signature(name)
        if sig:
            by_sig[sig].append(cp)

    def in_jis(cp: int) -> bool:
        try:
            chr(cp).encode("shift_jis")
            return True
        except (UnicodeEncodeError, ValueError):
            return False

    mapping: dict[int, int] = {}
    ambiguous: dict[str, int] = {}
    for cp, name in cmap.items():
        sig = signature(name)
        if not sig:
            continue
        twins = [x for x in by_sig[sig] if x != cp]
        if len(twins) != 1:
            if twins:
                ambiguous[f"U+{cp:04X}"] = len(twins) + 1
            continue
        twin = twins[0]
        # 原码位在 JIS 里、真字不在 → 这是被占用的位置
        if in_jis(cp) and not in_jis(twin):
            mapping[cp] = twin

    return mapping, ambiguous


def normalize_compat(ch: str) -> str:
    """字体里有不少「兼容汉字」（U+F900..FAFF，如 U+F92C 的 不）。

    它们视觉上等同标准字，但复制/搜索/字体覆盖都不可靠，转到标准区。
    只处理兼容区，避免 NFKC 把全角数字（游戏排版要用）改成半角。
    """
    cp = ord(ch)
    if 0xF900 <= cp <= 0xFAFF or 0x2E80 <= cp <= 0x2FDF:
        folded = unicodedata.normalize("NFKC", ch)
        if len(folded) == 1:
            return folded
    return ch


def fix_quotes(text: str) -> str:
    """cp932 的 0xFF07（全角撇号）在原文里当引号用，按出现顺序转成中文引号。"""
    out = []
    opening = True
    for ch in text:
        if ch == "\uff07":
            out.append("\u201c" if opening else "\u201d")
            opening = not opening
        else:
            out.append(ch)
    return "".join(out)


def convert_text(raw: bytes, mapping: dict[int, int]) -> tuple[str, int]:
    text = raw.decode("cp932", "replace")  # 汉化组用了 cp932 扩展区（如全角撇号）
    out = []
    changed = 0
    for ch in text:
        cp = ord(ch)
        twin = mapping.get(cp)
        if twin is not None:
            out.append(normalize_compat(chr(twin)))
            changed += 1
        else:
            out.append(normalize_compat(ch))
    return fix_quotes("".join(out)), changed


def main() -> None:
    root = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else ".")
    src = os.path.join(root, "data", "TEXT.DAT")
    if not os.path.isfile(src):
        raise SystemExit(f"找不到 {src}")

    print(f"[text] 字体: {find_font(root)}")
    mapping, ambiguous = build_mapping(find_font(root))
    print(f"[text] 反查到 {len(mapping)} 个被占用码位，{len(ambiguous)} 个多重同形（跳过）")

    blob = open(src, "rb").read()
    header, body = blob[:HEADER], blob[HEADER:]

    pos = 0
    records: list[tuple[int, bytes]] = []
    while pos + 4 <= len(body):
        record_id = int.from_bytes(body[pos:pos + 4], "little")
        end = body.find(b"\0", pos + 4)
        if end < 0:
            break
        records.append((record_id, body[pos + 4:end]))
        pos = end + 1
    print(f"[text] 记录数 {len(records)}")

    out = bytearray(header)
    # Old SJIS offsets -> new UTF-8 offsets. Scripts reference TEXT.DAT by
    # byte offset computed against the original file; re-encoding shifts every
    # record. The engine remaps through this table before reading.
    offset_map = bytearray()
    stats = {"records": 0, "chars_changed": 0, "decode_errors": 0}
    samples = []
    old_pos = HEADER
    for record_id, raw in records:
        text, changed = convert_text(raw, mapping)
        if "\ufffd" in text:
            stats["decode_errors"] += 1
        stats["records"] += 1
        stats["chars_changed"] += changed
        if changed and len(samples) < 12:
            samples.append((record_id, raw.decode("cp932", "replace")[:40], text[:40]))
        offset_map += old_pos.to_bytes(4, "little")
        offset_map += len(out).to_bytes(4, "little")
        out += record_id.to_bytes(4, "little")
        out += text.encode("utf-8")
        out.append(0)
        old_pos += len(raw) + 5  # id(4) + raw + NUL(1)

    dst = os.path.join(root, "data", "TEXT.DAT.utf8")
    open(dst, "wb").write(bytes(out))
    map_dst = os.path.join(root, "data", "TEXT.DAT.offsets")
    open(map_dst, "wb").write(bytes(offset_map))
    print(f"[text] 写出 {dst}（{len(out):,} 字节，原 {len(blob):,}）")
    print(f"[text] 偏移映射 {map_dst}（{len(offset_map):,} 字节，{len(records)} 条）")
    print(f"[text] 改写字符 {stats['chars_changed']:,}，解码异常记录 {stats['decode_errors']}")

    map_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "text_utf8_map.json")
    json.dump(
        {"mapping": {f"{k:04X}": f"{v:04X}" for k, v in sorted(mapping.items())}, "ambiguous": ambiguous},
        open(map_path, "w", encoding="utf-8"), indent=1,
    )
    print(f"[text] 映射表 {map_path}")

    print("\n抽样（原解码 -> 转换后）：")
    for record_id, before, after in samples:
        print(f"  id={record_id}\n    before: {before}\n    after : {after}")


if __name__ == "__main__":
    main()
