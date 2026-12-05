#!/usr/bin/env python3
"""用一份新的条目文件替换现成 game.spk 里的单个条目，重建索引与清单。

只对替换的那一条重新压缩，其余帧原样搬过去，所以很快。
用法: swap_entry.py <static目录> <条目名> <新文件> <输出目录>
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile


def brotli(path: str) -> bytes:
    fd, tmp = tempfile.mkstemp(suffix=".br")
    os.close(fd)
    try:
        subprocess.run(["brotli", "-q", "11", "-f", "-o", tmp, path], check=True,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return open(tmp, "rb").read()
    finally:
        os.unlink(tmp)


def main() -> None:
    src, name, repl, outdir = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4]
    manifest = json.load(open(os.path.join(src, "game.json")))
    blob = open(os.path.join(src, "game.spk"), "rb").read()
    os.makedirs(outdir, exist_ok=True)

    raw = open(repl, "rb").read()
    compressed = brotli(repl)
    print(f"[swap] {name}: {len(raw)} -> {len(compressed)}")

    frames = []
    for entry in manifest["entries"]:
        if entry["p"].lower() == name.lower():
            frames.append((entry, compressed, len(raw), 2))
        else:
            frames.append((entry, blob[entry["o"]:entry["o"] + entry["c"]], entry["n"], entry["m"]))

    entries = []
    cursor = 0
    raw_cursor = 0
    out = bytearray()
    for entry, data, n, method in frames:
        entries.append({"p": entry["p"], "n": n, "o": cursor, "r": raw_cursor,
                        "c": len(data), "m": method})
        out += data
        cursor += len(data)
        raw_cursor += n

    version = hashlib.sha1(
        "|".join(f'{e["p"]}:{e["n"]}:{e["m"]}' for e in entries).encode()).hexdigest()[:16]
    manifest["entries"] = entries
    manifest["version"] = version
    manifest["packed"] = cursor
    manifest["raw"] = raw_cursor

    open(os.path.join(outdir, "game.spk"), "wb").write(bytes(out))
    json.dump(manifest, open(os.path.join(outdir, "game.json"), "w", encoding="utf-8"),
              ensure_ascii=False, separators=(",", ":"))
    print(f"[swap] -> {outdir} version={version} packed={cursor}")


if __name__ == "__main__":
    main()
