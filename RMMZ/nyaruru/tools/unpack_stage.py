#!/usr/bin/env python3
"""Unpack Nyaruru boot.data + file0..4.data and stage all game files into staged/."""
from __future__ import annotations

import json
import shutil
import time
import urllib.parse
import zlib
from collections import Counter
from pathlib import Path

import numpy as np

ROOT = Path("/Users/bemly/Projects/webgame/RMMZ/nyaruru")
RAW = ROOT / "raw"
STAGED = ROOT / "staged"

C = 0x05F5A617
KEY = 0xA50CAD6D


def _make_nibble_lut(key: int) -> np.ndarray:
    nibs = []
    for s in range(0, 32, 4):
        v = key & (0x0F << s)
        if v & 0x80000000:
            v -= 0x100000000
        nibs.append((v >> s) & 0xFF)
    return np.array(nibs, dtype=np.uint8)


NIB_LUT = _make_nibble_lut(KEY)


def decrypt_bytes(data: bytes, offset: int = 0) -> bytes:
    n = len(data)
    if n == 0:
        return b""
    arr = np.frombuffer(data, dtype=np.uint8)
    idx = np.arange(offset + 1, offset + n + 1, dtype=np.int64)
    nib_idx = ((C % idx) & 7).astype(np.intp)
    # Note: ((C % idx) % 16) * 4 & 31 >> 2 == (C % idx) & 7
    out = arr ^ NIB_LUT[nib_idx]
    return out.tobytes()


def main() -> None:
    t0 = time.time()
    if STAGED.exists():
        shutil.rmtree(STAGED)
    STAGED.mkdir(parents=True, exist_ok=True)

    # 1. Decrypt boot.index & resource.index
    boot_idx = json.loads(zlib.decompress(decrypt_bytes((RAW / "boot.index").read_bytes())).decode("utf-8"))
    res_idx = json.loads(zlib.decompress(decrypt_bytes((RAW / "resource.index").read_bytes())).decode("utf-8"))

    # 2. Unpack boot.data
    boot_data = decrypt_bytes((RAW / "boot.data").read_bytes())
    unpacked_cnt = 0
    for url, meta in boot_idx["#content"].items():
        rel = urllib.parse.unquote(url)
        dst = STAGED / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(boot_data[meta["pos"] : meta["pos"] + meta["size"]])
        unpacked_cnt += 1

    # 3. Unpack file0..4.data
    file_cache: dict[int, bytes] = {}
    for url, meta in res_idx.items():
        fnum = meta["file"]
        if fnum not in file_cache:
            fp = RAW / f"file{fnum}.data"
            print(f"[unpack] Decrypting {fp.name} ({fp.stat().st_size/1048576:.1f} MiB)...", flush=True)
            file_cache[fnum] = decrypt_bytes(fp.read_bytes())
        rel = urllib.parse.unquote(url)
        dst = STAGED / rel
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(file_cache[fnum][meta["pos"] : meta["pos"] + meta["size"]])
        unpacked_cnt += 1
    file_cache.clear()
    print(f"[unpack] Unpacked {unpacked_cnt} files from boot.data + file*.data in {time.time()-t0:.1f}s", flush=True)

    # 4. Copy plain directories (js, css, effects, fonts, icon, movies)
    for sub in ("js", "css", "effects", "fonts", "icon", "movies"):
        src = RAW / sub
        if src.is_dir():
            shutil.copytree(src, STAGED / sub, dirs_exist_ok=True)
    # Remove main.bin from staged (will be replaced by plaintext main.js)
    mb = STAGED / "js" / "main.bin"
    if mb.exists():
        mb.unlink()

    # 5. Copy & un-reverse first 256 bytes of audio/bgm/*.ogg and audio/bgs/*.ogg (if needed)
    for sub_audio in ("bgm", "bgs"):
        src_d = RAW / "audio" / sub_audio
        if not src_d.is_dir():
            continue
        dst_d = STAGED / "audio" / sub_audio
        dst_d.mkdir(parents=True, exist_ok=True)
        cnt = 0
        for p in sorted(src_d.glob("*.ogg")):
            b = bytearray(p.read_bytes())
            if len(b) >= 256 and b[:4] != b"OggS":
                b[:256] = b[255::-1]
                assert b[:4] == b"OggS", f"Unexpected {sub_audio} header after un-reverse: {p.name} -> {bytes(b[:4])!r}"
            (dst_d / p.name).write_bytes(b)
            cnt += 1
        print(f"[unpack] Staged {cnt} {sub_audio} .ogg files", flush=True)

    # 6. Print inventory
    dir_sz: Counter[str] = Counter()
    ext_sz: Counter[str] = Counter()
    ext_cnt: Counter[str] = Counter()
    total = 0
    for p in STAGED.rglob("*"):
        if not p.is_file():
            continue
        sz = p.stat().st_size
        total += sz
        rel = p.relative_to(STAGED)
        top = rel.parts[0] if len(rel.parts) > 1 else "."
        if top in ("img", "audio") and len(rel.parts) > 2:
            top = f"{rel.parts[0]}/{rel.parts[1]}"
        dir_sz[top] += sz
        ext = p.suffix.lower() or "(none)"
        ext_sz[ext] += sz
        ext_cnt[ext] += 1

    print(f"\n[staged] Total: {total/1048576:.2f} MiB")
    print("By directory:")
    for k, v in dir_sz.most_common():
        print(f"  {k:24s} {v/1048576:8.2f} MiB")
    print("By extension:")
    for k, v in ext_sz.most_common(15):
        print(f"  {k:12s} {ext_cnt[k]:5d} files  {v/1048576:8.2f} MiB")


if __name__ == "__main__":
    main()
