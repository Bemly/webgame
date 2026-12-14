#!/usr/bin/env python3
"""Prepare the URGE WASM prototype directory for BLACK SOULS.

Steps:
1. Copy Game.js from vendor/urge-v261127/ to web/.
2. Strip DWARF debug custom sections from Game.wasm (~87.3 MiB -> ~15.2 MiB)
   without altering executable WASM sections.
3. Precompress Game.wasm and Game.js with brotli (if brotli CLI exists)
   and print exact cold-start payload metrics.
4. Generate web/async_mapping.js from the staged game directory using URGE's
   build_mapping.py (excluding editor-only *.txt tileset metadata files).
"""

import argparse
import os
import pathlib
import shutil
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent
VENDOR = ROOT / "vendor" / "urge-v261127"
WEB = ROOT / "web"
DEFAULT_GAME = ROOT.parent / "games" / "bs1-staged"


def read_uleb128(buf: bytes, pos: int) -> tuple[int, int]:
    result = 0
    shift = 0
    while True:
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not (b & 0x80):
            return result, pos
        shift += 7


def encode_uleb128(value: int) -> bytes:
    out = bytearray()
    while True:
        b = value & 0x7F
        value >>= 7
        if value:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def strip_wasm(src: pathlib.Path, dst: pathlib.Path) -> tuple[int, int]:
    data = src.read_bytes()
    if data[:4] != b"\x00asm":
        raise ValueError(f"{src} is not a valid WASM binary")

    out = bytearray(data[:8])
    pos = 8
    removed = []
    while pos < len(data):
        sec_id = data[pos]
        pos += 1
        sec_len, pos = read_uleb128(data, pos)
        sec_end = pos + sec_len
        if sec_id == 0:
            nlen, npos = read_uleb128(data, pos)
            cname = data[npos : npos + nlen].decode("utf-8", "replace")
            removed.append((cname, sec_len))
        else:
            out.append(sec_id)
            out.extend(encode_uleb128(sec_len))
            out.extend(data[pos:sec_end])
        pos = sec_end

    dst.write_bytes(out)
    print(f"[wasm] stripped {len(removed)} custom sections: "
          f"{len(data)/1048576:.2f} MiB -> {len(out)/1048576:.2f} MiB")
    return len(data), len(out)


def precompress(path: pathlib.Path) -> None:
    raw_size = path.stat().st_size
    brotli_bin = shutil.which("brotli")
    if not brotli_bin:
        print(f"[pack] {path.name}: raw={raw_size/1048576:.2f} MiB (brotli CLI not found)")
        return
    br_path = path.with_name(path.name + ".br")
    subprocess.run(
        [brotli_bin, "-f", "-q", "11", "-o", str(br_path), str(path)],
        check=True,
    )
    br_size = br_path.stat().st_size
    print(f"[pack] {path.name}: raw={raw_size/1048576:.2f} MiB, br(q11)={br_size/1048576:.2f} MiB")


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare URGE WASM prototype")
    parser.add_argument("--game", type=pathlib.Path, default=DEFAULT_GAME,
                        help=f"Staged game directory (default: {DEFAULT_GAME})")
    parser.add_argument("--keep-debug", action="store_true",
                        help="Do not strip DWARF debug sections from Game.wasm")
    parser.add_argument("--preload",
                        default="*.ini,*.acs,*.rgssad,*.rgss2a,*.rgss3a,Data/Scripts.*",
                        help="Preload glob patterns for build_mapping.py")
    args = parser.parse_args()

    if not VENDOR.is_dir():
        print(f"error: vendor URGE build missing at {VENDOR}", file=sys.stderr)
        return 1
    if not args.game.is_dir():
        print(f"error: staged game directory missing at {args.game}", file=sys.stderr)
        return 1

    WEB.mkdir(parents=True, exist_ok=True)

    # 1. Copy Game.js
    shutil.copy2(VENDOR / "Game.js", WEB / "Game.js")

    # 2. Copy or strip Game.wasm
    wasm_src = VENDOR / "Game.wasm"
    wasm_dst = WEB / "Game.wasm"
    if args.keep_debug:
        shutil.copy2(wasm_src, wasm_dst)
    else:
        strip_wasm(wasm_src, wasm_dst)

    # 3. Generate async_mapping.js (exclude RPG Maker editor-only Tilesets/*.txt)
    build_mapping = VENDOR / "tools" / "build_mapping.py"
    mapping_out = WEB / "async_mapping.js"
    subprocess.run(
        [
            sys.executable,
            str(build_mapping),
            "--input", str(args.game),
            "--output", str(mapping_out),
            "--preload", args.preload,
            "--exclude", "Graphics/Tilesets/*.txt",
        ],
        check=True,
    )

    # 4. Precompress engine assets for fast HTTP delivery
    precompress(wasm_dst)
    precompress(WEB / "Game.js")
    precompress(mapping_out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
