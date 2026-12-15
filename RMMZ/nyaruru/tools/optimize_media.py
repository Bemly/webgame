#!/usr/bin/env python3
"""Compress all Nyaruru audio to Ogg Opus (preserving & rescaling LOOPSTART/LOOPLENGTH
to 48 kHz) and re-encode splash video to AV1 WebM."""
from __future__ import annotations

import json
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path("/Users/bemly/Projects/webgame/RMMZ/nyaruru")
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


def compress_movies() -> None:
    src_dir = STAGED / "movies"
    if not src_dir.is_dir():
        return
    out_dir = CACHE / "movies"
    out_dir.mkdir(parents=True, exist_ok=True)
    for src in sorted(src_dir.glob("*.webm")):
        dst = out_dir / src.name
        orig_sz = src.stat().st_size
        if dst.is_file() and dst.stat().st_size > 0:
            continue
        tmp = dst.with_suffix(".tmp.webm")
        # Try SVT-AV1 in WebM (super fast & tiny, natively supported in Firefox/Zen & Chrome)
        cmd = [
            "ffmpeg", "-y", "-v", "error", "-i", str(src),
            "-c:v", "libsvtav1", "-crf", "36", "-preset", "6", "-pix_fmt", "yuv420p",
            "-c:a", "libopus", "-b:a", "48k",
            str(tmp),
        ]
        r = subprocess.run(cmd)
        if r.returncode == 0 and tmp.is_file() and 0 < tmp.stat().st_size < orig_sz:
            tmp.replace(dst)
            print(f"[video] {src.name}: {orig_sz/1024:.1f} KB -> {dst.stat().st_size/1024:.1f} KB (-{(1-dst.stat().st_size/orig_sz)*100:.1f}%)", flush=True)
        else:
            if tmp.exists():
                tmp.unlink()
            shutil.copy2(src, dst)
            print(f"[video] {src.name}: kept original ({orig_sz/1024:.1f} KB)", flush=True)


if __name__ == "__main__":
    compress_audio_opus(jobs=10)
    compress_movies()
