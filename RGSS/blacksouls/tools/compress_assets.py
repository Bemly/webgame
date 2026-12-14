#!/usr/bin/env python3
"""Compress staged BLACK SOULS 1/2 assets for URGE WASM (WebP + Opus-in-OGG).

URGE v261127 natively decodes:
- WebP via SDL_image (IMG_LoadTyped_IO with .webp extension)
- Opus via miniaudio libopus backend (.ogg container per RFC 7845, compatible
  with RGSS scripts checking .ogg)
- Extensionless lookup in IOService::OpenRead automatically resolves .webp/.ogg
  without modifying any Ruby scripts.

Usage:
  python3 tools/compress_assets.py --src games/bs1-staged --dst games/bs1-compressed --workers 12 --method 4
"""
import argparse
import collections
import concurrent.futures
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

CRISP_GFX_DIRS = {"system", "characters", "tilesets"}
IMAGE_EXTS = {".png"}
AUDIO_EXTS = {".wav", ".mp3", ".ogg"}


def process_one(task: tuple[Path, Path, str, int]) -> tuple[str, int, int, str]:
    src, dst_root, rel_posix, method = task
    rel_parts = rel_posix.split("/")
    low_parts = [p.lower() for p in rel_parts]
    ext = src.suffix.lower()
    src_size = src.stat().st_size

    # Skip RPG Maker editor-only tileset metadata .txt
    if len(low_parts) >= 3 and low_parts[0] == "graphics" and low_parts[1] == "tilesets" and ext == ".txt":
        return ("skipped_txt", src_size, 0, rel_posix)

    dst_orig = dst_root / rel_posix
    dst_orig.parent.mkdir(parents=True, exist_ok=True)

    # 1. PNG -> WebP (cwebp -m <method>)
    if ext in IMAGE_EXTS and low_parts[0] == "graphics":
        subdir = low_parts[1] if len(low_parts) >= 2 else ""
        q = "88" if subdir in CRISP_GFX_DIRS else "80"
        aq = "100" if subdir in CRISP_GFX_DIRS else "95"
        dst_webp = dst_orig.with_suffix(".webp")
        if dst_webp.is_file() and dst_webp.stat().st_size > 0:
            return ("image_webp", src_size, dst_webp.stat().st_size, rel_posix)
        tmp = dst_webp.with_suffix(".webp.tmp")
        cmd = [
            "cwebp", "-quiet", "-m", str(method),
            "-q", q, "-alpha_q", aq, "-sharp_yuv",
            str(src), "-o", str(tmp),
        ]
        r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode == 0 and tmp.is_file() and 0 < tmp.stat().st_size < src_size:
            tmp.replace(dst_webp)
            return ("image_webp", src_size, dst_webp.stat().st_size, rel_posix)
        if tmp.exists():
            tmp.unlink()
        shutil.copy2(src, dst_orig)
        return ("image_kept", src_size, src_size, rel_posix)

    # 2. WAV / MP3 / OGG -> Opus in Ogg container (.ogg)
    if ext in AUDIO_EXTS and low_parts[0] == "audio":
        subdir = low_parts[1] if len(low_parts) >= 2 else ""
        if subdir == "bgm":
            bitrate = "96k"
        elif subdir in ("bgs", "me"):
            bitrate = "64k"
        else:
            bitrate = "48k"
        dst_ogg = dst_orig.with_suffix(".ogg")
        # If there's a stem collision with another audio format already converted, keep unique or skip
        if dst_ogg.is_file() and dst_ogg.stat().st_size > 0 and ext == ".ogg":
            return ("audio_opus", src_size, dst_ogg.stat().st_size, rel_posix)
        tmp = dst_ogg.with_name(dst_ogg.name + ".tmp.ogg")
        cmd = [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(src),
            "-vn", "-map_metadata", "0",
            "-c:a", "libopus", "-b:a", bitrate, "-vbr", "on", "-compression_level", "10",
            "-f", "ogg", str(tmp),
        ]
        r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode == 0 and tmp.is_file() and 0 < tmp.stat().st_size < src_size:
            tmp.replace(dst_ogg)
            return ("audio_opus", src_size, dst_ogg.stat().st_size, rel_posix)
        if tmp.exists():
            tmp.unlink()
        shutil.copy2(src, dst_orig)
        return ("audio_kept", src_size, src_size, rel_posix)

    # 3. Copy everything else verbatim
    if not dst_orig.is_file():
        shutil.copy2(src, dst_orig)
    return ("copied", src_size, src_size, rel_posix)


def main() -> int:
    ap = argparse.ArgumentParser(description="Compress RGSS3 staged assets to WebP + Opus-in-OGG")
    ap.add_argument("--src", type=Path, required=True)
    ap.add_argument("--dst", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=os.cpu_count() or 8)
    ap.add_argument("--method", type=int, default=4, help="cwebp -m effort (0-6, default 4)")
    ap.add_argument("--clean", action="store_true", help="Remove dst before starting")
    args = ap.parse_args()

    src_root = args.src.resolve()
    dst_root = args.dst.resolve()
    if args.clean and dst_root.exists():
        shutil.rmtree(dst_root)
    dst_root.mkdir(parents=True, exist_ok=True)

    tasks = []
    for p in sorted(src_root.rglob("*")):
        if p.is_file():
            tasks.append((p, dst_root, p.relative_to(src_root).as_posix(), args.method))

    t0 = time.time()
    stats = collections.defaultdict(lambda: [0, 0, 0])  # count, src_bytes, dst_bytes
    done = 0
    total = len(tasks)
    print(f"[compress] {src_root.name} -> {dst_root.name}: {total} files, workers={args.workers}, cwebp -m {args.method}", flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        for kind, s_sz, d_sz, _ in ex.map(process_one, tasks):
            stats[kind][0] += 1
            stats[kind][1] += s_sz
            stats[kind][2] += d_sz
            done += 1
            if done % 500 == 0 or done == total:
                elapsed = time.time() - t0
                print(f"  [{done}/{total}] {elapsed:.1f}s", flush=True)

    tot_src = sum(v[1] for v in stats.values())
    tot_dst = sum(v[2] for v in stats.values())
    elapsed = time.time() - t0
    print(f"\n=== SUMMARY ({src_root.name} -> {dst_root.name}, {elapsed:.1f}s) ===")
    for k, (cnt, sb, db) in sorted(stats.items()):
        ratio = (1 - db / sb) * 100 if sb else 0
        print(f"  {k:12s}: {cnt:4d} files | {sb/1048576:7.2f} MiB -> {db/1048576:7.2f} MiB (-{ratio:.1f}%)")
    tot_ratio = (1 - tot_dst / tot_src) * 100 if tot_src else 0
    print(f"  TOTAL       : {total:4d} files | {tot_src/1048576:7.2f} MiB -> {tot_dst/1048576:7.2f} MiB (-{tot_ratio:.1f}%)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
