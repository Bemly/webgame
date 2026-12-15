#!/usr/bin/env python3
"""Compress all Nyakori Ogg audio to Ogg Opus (preserving & rescaling LOOPSTART/LOOPLENGTH
to 48 kHz) and subset SourceHanSansCN-Regular.ttf to only used characters."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fontTools import subset

ROOT = Path("/Users/bemly/Projects/webgame/RMMV/nyakori")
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
    staged_types = json.loads((CACHE / "staged_types.json").read_text("utf-8"))

    tasks: list[tuple[str, Path, Path]] = []
    for rel, kind in sorted(staged_types.items()):
        if kind != "ogg":
            continue
        src = STAGED / rel
        if not src.is_file():
            continue
        dst = out_root / f"{src.name}.ogg"
        tasks.append((rel, src, dst))

    print(f"[opus] Encoding {len(tasks)} audio files to Ogg Opus (jobs={jobs})...", flush=True)
    t0 = time.time()

    def enc_one(item: tuple[str, Path, Path]) -> tuple[int, int, int]:
        rel, src, dst = item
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
        if orig_sz >= 250_000:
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
    staged_types = json.loads((CACHE / "staged_types.json").read_text("utf-8"))

    print("[fonts] Collecting all Unicode codepoints used in JSON, Localization.xlsx, and mrd.min.js ...", flush=True)
    chars: set[str] = set()
    # Always include ASCII + common punctuation + Japanese/Chinese symbols
    for cp in range(0x20, 0x7F):
        chars.add(chr(cp))
    chars.update("…—·「」『』【】（）！？，。、：；“”‘’～♪♥♡★☆○●◎◇◆□■△▲▽▼←→↑↓※×÷±％℃")

    # 1. All decrypted JSON files
    for rel, kind in staged_types.items():
        if kind == "json":
            chars.update((STAGED / rel).read_text("utf-8", errors="ignore"))
        elif kind == "xlsx":
            with zipfile.ZipFile(STAGED / rel) as zf:
                for n in zf.namelist():
                    if n.endswith(".xml"):
                        chars.update(zf.read(n).decode("utf-8", errors="ignore"))

    # 2. Only game UI strings from mrd.min.js (exclude bundled xlsx cptable!)
    js_text = (STAGED / "js/mrd.min.js").read_text("utf-8", errors="ignore")
    import re
    for m in re.finditer(r'STATIC_TEXT_[A-Z0-9_]+="([^"]*)"', js_text):
        s = m.group(1)
        chars.update(s)
        for u in re.findall(r"\\u([0-9a-fA-F]{4})", s):
            chars.add(chr(int(u, 16)))

    unicodes = sorted(ord(c) for c in chars if ord(c) >= 0x20)
    print(f"[fonts] Unique codepoints collected: {len(unicodes)}", flush=True)

    src = STAGED / "fonts/SourceHanSansCN-Regular.ttf"
    dst = out_root / src.name
    opts = subset.Options()
    opts.layout_features = ["*"]
    opts.name_IDs = ["*"]
    opts.notdef_outline = True
    font = subset.load_font(str(src), opts)
    subsetter = subset.Subsetter(options=opts)
    subsetter.populate(unicodes=unicodes)
    subsetter.subset(font)
    subset.save_font(font, str(dst), opts)
    print(
        f"[fonts] {src.name}: {src.stat().st_size/1048576:.2f} MiB -> {dst.stat().st_size/1048576:.2f} MiB "
        f"(-{(1 - dst.stat().st_size/src.stat().st_size)*100:.1f}%)",
        flush=True,
    )


if __name__ == "__main__":
    compress_audio_opus(jobs=10)
    subset_fonts()
