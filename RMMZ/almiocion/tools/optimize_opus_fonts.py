#!/usr/bin/env python3
"""Compress all RMMZ audio to Ogg Opus (preserving & rescaling LOOPSTART/LOOPLENGTH
to 48 kHz) and subset TTF fonts to only characters used by the game."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fontTools import subset

ROOT = Path("/Users/bemly/Projects/webgame/RMMZ/almiocion")
STAGED = ROOT / "staged"
CACHE = ROOT / "compress_cache"


def probe_audio(path: Path) -> tuple[int, dict[str, str]]:
    out = subprocess.check_output(
        [
            "ffprobe", "-v", "error", "-select_streams", "a:0",
            "-show_entries", "stream=sample_rate:stream_tags=LOOPSTART,LOOPLENGTH:format_tags=LOOPSTART,LOOPLENGTH",
            "-of", "json", str(path),
        ],
        text=True,
    )
    info = json.loads(out)
    sr = 48000
    tags: dict[str, str] = {}
    if info.get("streams"):
        st = info["streams"][0]
        if st.get("sample_rate"):
            sr = int(st["sample_rate"])
        for k, v in (st.get("tags") or {}).items():
            if k.upper() in ("LOOPSTART", "LOOPLENGTH"):
                tags[k.upper()] = str(v)
    for k, v in (info.get("format", {}).get("tags") or {}).items():
        if k.upper() in ("LOOPSTART", "LOOPLENGTH") and k.upper() not in tags:
            tags[k.upper()] = str(v)
    return sr, tags


def compress_audio_opus(jobs: int = 10) -> None:
    out_root = CACHE / "audio_opus"
    out_root.mkdir(parents=True, exist_ok=True)

    tasks: list[tuple[str, Path, Path]] = []
    for sub in ("bgm", "bgs", "me", "se"):
        d = STAGED / "audio" / sub
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.ogg")):
            dst = out_root / sub / p.name
            dst.parent.mkdir(parents=True, exist_ok=True)
            tasks.append((sub, p, dst))

    print(f"[opus] Encoding {len(tasks)} audio files to Ogg Opus (jobs={jobs})...", flush=True)
    t0 = time.time()

    def enc_one(item: tuple[str, Path, Path]) -> tuple[int, int, int]:
        sub, src, dst = item
        orig_sz = src.stat().st_size
        if dst.is_file() and dst.stat().st_size > 0:
            return (orig_sz, dst.stat().st_size, 0)

        sr, tags = probe_audio(src)
        meta_args: list[str] = []
        loop_fixed = 0
        for k in ("LOOPSTART", "LOOPLENGTH"):
            if k in tags:
                try:
                    val = int(tags[k])
                    if sr != 48000:
                        val = round(val * 48000 / sr)
                    meta_args.extend(["-metadata:s:a:0", f"{k}={val}"])
                    loop_fixed = 1
                except ValueError:
                    pass

        tmp = dst.with_suffix(".tmp.ogg")
        if sub == "bgm":
            codec_args = ["-c:a", "libopus", "-b:a", "36k", "-vbr", "on", "-compression_level", "10", "-application", "audio"]
        else:
            codec_args = ["-c:a", "libopus", "-b:a", "24k", "-ac", "1", "-vbr", "on", "-compression_level", "10", "-application", "audio"]

        cmd = ["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn"] + codec_args + meta_args + [str(tmp)]
        r = subprocess.run(cmd)
        if r.returncode == 0 and tmp.is_file() and 0 < tmp.stat().st_size < orig_sz:
            tmp.replace(dst)
        else:
            if tmp.exists():
                tmp.unlink()
            shutil.copy2(src, dst)
        return (orig_sz, dst.stat().st_size, loop_fixed)

    tot_in = tot_out = loop_cnt = 0
    with ThreadPoolExecutor(max_workers=jobs) as ex:
        for sb, db, lf in ex.map(enc_one, tasks):
            tot_in += sb; tot_out += db; loop_cnt += lf

    print(
        f"[opus] Done in {time.time()-t0:.1f}s: {tot_in/1048576:.2f} MiB -> {tot_out/1048576:.2f} MiB "
        f"(-{(1-tot_out/tot_in)*100:.1f}%, {loop_cnt} looping tracks preserved)",
        flush=True,
    )


def subset_fonts() -> None:
    out_root = CACHE / "fonts"
    out_root.mkdir(parents=True, exist_ok=True)

    print("[fonts] Collecting all Unicode codepoints used in data/ and js/ ...", flush=True)
    chars: set[str] = set()
    for pat in ("data/*.json", "js/plugins.js", "js/plugins/*.js", "js/rmmz_*.js"):
        for p in sorted(STAGED.glob(pat)):
            if p.is_file():
                chars.update(p.read_text("utf-8", errors="replace"))

    # Add safe baseline ranges: ASCII, Latin-1, punctuation, Kana, Fullwidth
    codepoints = {ord(c) for c in chars if ord(c) >= 0x20}
    for lo, hi in (
        (0x0020, 0x007E),
        (0x00A0, 0x00FF),
        (0x2000, 0x206F),
        (0x2190, 0x21FF),
        (0x2500, 0x25FF),
        (0x2600, 0x26FF),
        (0x3000, 0x30FF),  # CJK punct + Hiragana + Katakana
        (0xFF00, 0xFFEF),  # Fullwidth ASCII & halfwidth Kana
    ):
        codepoints.update(range(lo, hi + 1))

    print(f"[fonts] Total unique codepoints to keep: {len(codepoints)}", flush=True)

    tot_in = tot_out = 0
    for fp in sorted((STAGED / "fonts").glob("*.ttf")):
        dst = out_root / fp.name
        orig_sz = fp.stat().st_size
        tot_in += orig_sz

        options = subset.Options()
        options.layout_features = ["*"]
        options.hinting = False
        options.desubroutinize = False
        font = subset.load_font(str(fp), options)
        subsetter = subset.Subsetter(options=options)
        subsetter.populate(unicodes=codepoints)
        subsetter.subset(font)
        subset.save_font(font, str(dst), options)
        font.close()

        new_sz = dst.stat().st_size
        tot_out += new_sz
        print(f"  {fp.name:28s}: {orig_sz/1048576:5.2f} MiB -> {new_sz/1048576:5.2f} MiB (-{(1-new_sz/orig_sz)*100:.1f}%)", flush=True)

    print(f"[fonts] Total TTF: {tot_in/1048576:.2f} MiB -> {tot_out/1048576:.2f} MiB (-{(1-tot_out/tot_in)*100:.1f}%)", flush=True)


if __name__ == "__main__":
    compress_audio_opus(jobs=10)
    subset_fonts()
