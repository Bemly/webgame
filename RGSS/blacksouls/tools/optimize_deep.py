#!/usr/bin/env python3
"""Deep non-engine-recompile optimization for BLACK SOULS 1 & 2 URGE WASM builds:
1. Safe pruning of unreferenced Audio/Graphics (never touching dynamic `[...]` voice files).
2. Single-generation Opus-in-OGG re-encode from untouched *-staged originals:
   BGM -> 56k, BGS/ME -> 40k, SE -> 32k (keeps original if smaller).
3. Font subsetting via fontTools.subset keeping every character present in
   Data/*.rvdata2, Scripts/*.rb, Kanji_CHS.dat, ASCII, Hiragana/Katakana, CJK punctuation.
"""
import argparse
import collections
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import time
import zlib
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rm_marshal  # noqa: E402

AUDIO_EXTS = {".wav", ".mp3", ".ogg"}


def build_reference_corpus(staged_dir: Path, scripts_dir: Path | None) -> tuple[bytes, set[str]]:
    corpus = bytearray()
    chars: set[str] = set()

    def harvest_text(raw: bytes) -> None:
        try:
            s = raw.decode("utf-8", errors="ignore")
            chars.update(s)
        except Exception:
            pass

    for p in sorted((staged_dir / "Data").glob("*.rvdata2")):
        b = p.read_bytes()
        corpus.extend(b)
        if p.name == "Scripts.rvdata2":
            # Also decompress script entries so both filenames and characters inside scripts are covered
            try:
                arr = rm_marshal.loads(b)
                if isinstance(arr, list):
                    for item in arr:
                        if isinstance(item, list) and len(item) >= 3 and isinstance(item[2], bytes):
                            try:
                                src = zlib.decompress(item[2])
                                corpus.extend(src)
                                harvest_text(src)
                            except Exception:
                                pass
            except Exception:
                pass
        else:
            harvest_text(b)

    for p in sorted((staged_dir / "Data").glob("*.dat")):
        b = p.read_bytes()
        harvest_text(b)

    if scripts_dir and scripts_dir.is_dir():
        for p in sorted(scripts_dir.glob("*.rb")):
            b = p.read_bytes()
            corpus.extend(b)
            harvest_text(b)

    return bytes(corpus).lower(), chars


def prune_unused(comp_dir: Path, corpus_low: bytes) -> tuple[int, int, list[str]]:
    pruned = []
    saved = 0
    for sub in ("Audio", "Graphics"):
        d = comp_dir / sub
        if not d.is_dir():
            continue
        for p in sorted(d.rglob("*")):
            if not p.is_file():
                continue
            stem = p.stem
            # Never prune dynamic bracket-tagged files (e.g. death voices) or System/Titles/Window core assets
            rel_low = p.relative_to(comp_dir).as_posix().lower()
            if "[" in stem or "]" in stem:
                continue
            if rel_low.startswith(("graphics/system/", "graphics/titles1/", "graphics/titles2/")):
                continue
            if stem.encode("utf-8").lower() not in corpus_low:
                sz = p.stat().st_size
                saved += sz
                pruned.append(p.relative_to(comp_dir).as_posix())
                p.unlink()
    return len(pruned), saved, pruned


def reencode_audio_one(task: tuple[Path, Path, str, str]) -> tuple[str, int, int]:
    src, dst_ogg, bitrate, orig_rel = task
    src_size = src.stat().st_size
    tmp = dst_ogg.with_name(dst_ogg.name + ".tmp2.ogg")
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src),
        "-vn", "-map_metadata", "0",
        "-c:a", "libopus", "-b:a", bitrate, "-vbr", "on", "-compression_level", "10",
        "-f", "ogg", str(tmp),
    ]
    r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if r.returncode == 0 and tmp.is_file() and 0 < tmp.stat().st_size < src_size:
        # Remove any non-.ogg leftover of same stem
        orig_dst = dst_ogg.parent / Path(orig_rel).name
        if orig_dst != dst_ogg and orig_dst.is_file():
            orig_dst.unlink()
        tmp.replace(dst_ogg)
        return ("reencoded", src_size, dst_ogg.stat().st_size)
    if tmp.exists():
        tmp.unlink()
    return ("kept", src_size, src_size)


def subset_fonts(staged_dir: Path, comp_dir: Path, chars: set[str]) -> list[tuple[str, int, int]]:
    from fontTools import subset  # noqa: PLC0415
    from fontTools.ttLib import TTFont  # noqa: PLC0415

    # Build comprehensive safe character set: all game chars + ASCII + Hiragana/Katakana + CJK punctuation + Fullwidth
    unicodes: set[int] = set(ord(c) for c in chars if ord(c) >= 0x20)
    unicodes.update(range(0x0020, 0x007F))  # ASCII
    unicodes.update(range(0x2000, 0x2070))  # General punctuation
    unicodes.update(range(0x2190, 0x21FF))  # Arrows
    unicodes.update(range(0x25A0, 0x26FF))  # Geometric / Misc symbols (★☆♥♦ etc.)
    unicodes.update(range(0x3000, 0x30FF))  # CJK punctuation + Hiragana + Katakana
    unicodes.update(range(0xFF00, 0xFFEF))  # Halfwidth & Fullwidth forms

    results = []
    src_fonts = staged_dir / "Fonts"
    dst_fonts = comp_dir / "Fonts"
    dst_fonts.mkdir(parents=True, exist_ok=True)
    for fp in sorted(src_fonts.glob("*.ttf")):
        dst_fp = dst_fonts / fp.name
        orig_sz = fp.stat().st_size
        font = TTFont(str(fp))
        opts = subset.Options()
        opts.layout_features = ["*"]
        opts.name_IDs = ["*"]
        opts.notdef_outline = True
        subsetter = subset.Subsetter(options=opts)
        subsetter.populate(unicodes=unicodes)
        subsetter.subset(font)
        font.save(str(dst_fp))
        font.close()
        new_sz = dst_fp.stat().st_size
        results.append((fp.name, orig_sz, new_sz))
    return results


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--staged", type=Path, required=True)
    ap.add_argument("--comp", type=Path, required=True)
    ap.add_argument("--scripts", type=Path, default=None)
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--bgm-br", default="56k")
    ap.add_argument("--bgs-br", default="40k")
    ap.add_argument("--se-br", default="32k")
    args = ap.parse_args()

    t0 = time.time()
    before_bytes = sum(p.stat().st_size for p in args.comp.rglob("*") if p.is_file())
    print(f"[deep] {args.comp.name} start: {before_bytes/1048576:.2f} MiB", flush=True)

    corpus_low, chars = build_reference_corpus(args.staged, args.scripts)
    print(f"[deep] harvested {len(chars)} unique chars from Data+Scripts", flush=True)

    # 1. Prune unused Audio/Graphics
    p_cnt, p_saved, p_list = prune_unused(args.comp, corpus_low)
    print(f"[deep] pruned {p_cnt} unreferenced files (-{p_saved/1048576:.2f} MiB)", flush=True)

    # 2. Single-generation Opus re-encode for surviving Audio files
    # Map surviving audio stems in comp_dir back to staged originals
    surviving_stems = set()
    for p in (args.comp / "Audio").rglob("*"):
        if p.is_file():
            surviving_stems.add((p.parent.relative_to(args.comp).as_posix().lower(), p.stem.lower()))

    tasks = []
    for p in sorted((args.staged / "Audio").rglob("*")):
        if not p.is_file() or p.suffix.lower() not in AUDIO_EXTS:
            continue
        rel_dir = p.parent.relative_to(args.staged).as_posix()
        if (rel_dir.lower(), p.stem.lower()) not in surviving_stems:
            continue
        sub = rel_dir.split("/")[1].lower() if "/" in rel_dir else ""
        br = args.bgm_br if sub == "bgm" else (args.bgs_br if sub in ("bgs", "me") else args.se_br)
        dst_ogg = (args.comp / rel_dir / p.name).with_suffix(".ogg")
        tasks.append((p, dst_ogg, br, p.relative_to(args.staged).as_posix()))

    print(f"[deep] re-encoding {len(tasks)} surviving audio files (BGM={args.bgm_br}, BGS/ME={args.bgs_br}, SE={args.se_br})...", flush=True)
    re_cnt = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        for status, _, _ in ex.map(reencode_audio_one, tasks):
            if status == "reencoded":
                re_cnt += 1
    print(f"[deep] re-encoded {re_cnt}/{len(tasks)} audio files ({time.time()-t0:.1f}s)", flush=True)

    # 3. Subset fonts
    f_res = subset_fonts(args.staged, args.comp, chars)
    for fn, osz, nsz in f_res:
        print(f"[deep] font {fn}: {osz/1048576:.2f} MiB -> {nsz/1048576:.2f} MiB (-{(1-nsz/osz)*100:.1f}%)", flush=True)

    after_bytes = sum(p.stat().st_size for p in args.comp.rglob("*") if p.is_file())
    print(f"=== DEEP SUMMARY ({args.comp.name}, {time.time()-t0:.1f}s): "
          f"{before_bytes/1048576:.2f} MiB -> {after_bytes/1048576:.2f} MiB "
          f"(saved {(before_bytes-after_bytes)/1048576:.2f} MiB) ===", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
