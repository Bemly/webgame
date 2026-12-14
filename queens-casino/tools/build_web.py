#!/usr/bin/env python3
"""Build static browser-ready distribution of Queens Casino.

Reads extracted renderer assets (from raw/app_unpacked/out/renderer/ or directly
from an Electron app.asar via --asar), applies minimal non-invasive web fixes,
transcodes Ogg Vorbis & 8-bit PCM WAV SFX via ffmpeg for Safari/iOS/Chromium
compatibility, injects browser shim/shell assets, and validates the output.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import wave
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DEFAULT_RENDERER_DIR = ROOT_DIR / "raw" / "app_unpacked" / "out" / "renderer"
DEFAULT_WEB_DIR = ROOT_DIR / "web"
DEFAULT_DIST_DIR = ROOT_DIR / "dist"
DEFAULT_ICON_PATH = (
    ROOT_DIR / "raw" / "resources" / "app.asar.unpacked" / "resources" / "icon.png"
)
DEFAULT_PINNED_SAVE = ROOT_DIR / "raw" / "save" / "save3.json"
DEFAULT_PINNED_SLOT = "save3.json"
DEFAULT_PINNED_LABEL = "PC通关存档"
DEFAULT_CACHE_DIR = ROOT_DIR / "raw" / "compress_cache"
SLOT_FILENAME_RE = re.compile(r"^(?:auto)?save[1-3]\.json$")

SKIP_FILENAMES = {"desktop.ini", "Thumbs.db", ".DS_Store"}
UNUSED_REL_PATHS = {
    # Unreferenced audio
    "sounds/bgm/chara5_2.mp3",
    "sounds/se/scene_208.mp3",
    "sounds/se/turn_start.ogg",
    # Unreferenced marketing / title / misc images
    "images/queens/ogp.png",
    "images/queens/etc/senden.png",
    "images/queens/etc/title.png",
    "images/queens/etc/title_thin.png",
    "images/queens/backgrounds/title_43.png",
    # Unreferenced / cut CG scene frames (0 references in scenes & scene_says masterdata)
    "scenes/scene12_1.png",
    "scenes/scene12_2.png",
    "scenes/scene13_1.png",
    "scenes/scene14_1.png",
    "scenes/scene41_11.png",
    "scenes/scene42_4.png",
    "scenes/scene42_8.png",
    "scenes/scene42_9.png",
    "scenes/scene42_10.png",
    "scenes/scene83_0.png",
    # Unreferenced icon GIFs (0 references in skills/buffs/achievements/fieldEffects/static UI)
    "images/queens/icons/armor.gif",
    "images/queens/icons/book.gif",
    "images/queens/icons/bow.gif",
    "images/queens/icons/card3.gif",
    "images/queens/icons/dark.gif",
    "images/queens/icons/diffuse.gif",
    "images/queens/icons/feather.gif",
    "images/queens/icons/fill.gif",
    "images/queens/icons/fire.gif",
    "images/queens/icons/heal_ii.gif",
    "images/queens/icons/instant.gif",
    "images/queens/icons/kama.gif",
    "images/queens/icons/massive.gif",
    "images/queens/icons/nasu.gif",
    "images/queens/icons/negi.gif",
    "images/queens/icons/piman.gif",
    "images/queens/icons/postpone.gif",
    "images/queens/icons/potion.gif",
    "images/queens/icons/rabbit.gif",
    "images/queens/icons/skill.gif",
    "images/queens/icons/unlock.gif",
}
WEB_FILES = ("shim.js", "shell.js", "shell.css")

CSP_META = (
    '<meta http-equiv="Content-Security-Policy" '
    "content=\"default-src 'self'; script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; "
    "media-src 'self' data: blob:; "
    "connect-src 'self' data: blob:; "
    "font-src 'self' data:;\" />"
)


def find_ffmpeg(explicit: str | None = None) -> str:
    candidates = []
    if explicit:
        candidates.append(explicit)
    which = shutil.which("ffmpeg")
    if which:
        candidates.append(which)
    candidates.extend(["/usr/local/bin/ffmpeg", "/opt/homebrew/bin/ffmpeg", "/usr/bin/ffmpeg"])
    for cand in candidates:
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    raise RuntimeError(
        "ffmpeg not found. Install ffmpeg or pass --ffmpeg /path/to/ffmpeg."
    )


def extract_renderer_from_asar(asar_path: Path, dest_dir: Path) -> Path:
    """Extract out/renderer/ from an Electron ASAR archive using Python stdlib."""
    if not asar_path.is_file():
        raise FileNotFoundError(f"ASAR file not found: {asar_path}")

    with asar_path.open("rb") as f:
        size_pickle_len, header_size, _header_pickle_len, json_len = struct.unpack(
            "<IIII", f.read(16)
        )
        if size_pickle_len != 4:
            raise ValueError(f"Unexpected ASAR size_pickle_len: {size_pickle_len}")
        data_offset = 8 + header_size
        header = json.loads(f.read(json_len).decode("utf-8"))

        node = header
        for part in ("out", "renderer"):
            files_map = node.get("files") if isinstance(node, dict) else None
            if not files_map or part not in files_map:
                raise ValueError(f"ASAR archive missing 'out/renderer/' directory (missing '{part}')")
            node = files_map[part]

        renderer_out = dest_dir / "renderer"
        renderer_out.mkdir(parents=True, exist_ok=True)
        extracted = 0

        def walk(cur: dict, rel: Path) -> None:
            nonlocal extracted
            if "files" in cur:
                (renderer_out / rel).mkdir(parents=True, exist_ok=True)
                for name, child in cur["files"].items():
                    walk(child, rel / name)
            elif "link" in cur or cur.get("unpacked"):
                return
            else:
                offset = int(cur["offset"])
                size = int(cur["size"])
                f.seek(data_offset + offset)
                data = f.read(size)
                if len(data) != size:
                    raise IOError(f"Short read for {rel}: expected {size}, got {len(data)}")
                integrity = cur.get("integrity")
                if integrity and integrity.get("algorithm") == "SHA256":
                    digest = hashlib.sha256(data).hexdigest()
                    if digest != integrity.get("hash"):
                        raise ValueError(f"SHA256 integrity mismatch for {rel}")
                target = renderer_out / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                extracted += 1

        walk(node, Path("."))

    print(f"[asar] Extracted {extracted} renderer files from {asar_path}")
    return renderer_out


def copy_renderer_tree(src: Path, dst: Path, prune_unused: bool = True) -> tuple[int, int]:
    """Copy renderer directory tree to dst while skipping OS junk and unreferenced files."""
    if not src.is_dir():
        raise FileNotFoundError(f"Renderer source directory not found: {src}")
    if dst.exists():
        shutil.rmtree(dst)
    dst.mkdir(parents=True, exist_ok=True)

    copied = 0
    skipped = 0
    for root, dirs, files in os.walk(src):
        dirs.sort()
        rel_root = Path(root).relative_to(src)
        target_root = dst / rel_root
        target_root.mkdir(parents=True, exist_ok=True)
        for fn in sorted(files):
            if fn in SKIP_FILENAMES:
                skipped += 1
                continue
            rel_posix = (rel_root / fn).as_posix()
            if prune_unused and rel_posix in UNUSED_REL_PATHS:
                skipped += 1
                continue
            shutil.copy2(Path(root) / fn, target_root / fn)
            copied += 1
    return copied, skipped


def copy_web_assets(web_dir: Path, dist_dir: Path, allow_missing: bool) -> list[str]:
    dist_web = dist_dir / "web"
    dist_web.mkdir(parents=True, exist_ok=True)
    copied = []
    missing = []
    for name in WEB_FILES:
        src = web_dir / name
        if src.is_file():
            shutil.copy2(src, dist_web / name)
            copied.append(name)
        else:
            missing.append(name)
    if missing and not allow_missing:
        raise FileNotFoundError(
            f"Missing required web assets in {web_dir}: {', '.join(missing)}"
        )
    if missing:
        print(f"[warn] Missing web assets (allowed by --allow-missing-web): {', '.join(missing)}")
    return copied


def write_pinned_save_script(
    dist_dir: Path,
    pinned_save_path: Path | None,
    pinned_slot: str,
    pinned_label: str,
) -> dict:
    """Optionally emit dist/web/pinned_save.js containing a read-only pinned PC save."""
    if not pinned_save_path:
        return {"enabled": False}
    if not pinned_save_path.is_file():
        return {"enabled": False}
    if not SLOT_FILENAME_RE.match(pinned_slot):
        raise ValueError(f"Invalid --pinned-slot '{pinned_slot}' (expected save1-3.json or autosave1-3.json)")
    raw_text = pinned_save_path.read_text(encoding="utf-8")
    parsed = json.loads(raw_text)
    if not isinstance(parsed, dict):
        raise ValueError(f"Pinned save must be a JSON object: {pinned_save_path}")
    payload = {
        pinned_slot: {
            "label": pinned_label,
            "data": raw_text,
        }
    }
    js_content = (
        "/* Auto-generated by tools/build_web.py — do not commit personal save data. */\n"
        "(function (global) {\n"
        "  'use strict';\n"
        f"  global.__queensPinnedSaves = {json.dumps(payload, ensure_ascii=False)};\n"
        "})(typeof window !== 'undefined' ? window : globalThis);\n"
    )
    out_path = dist_dir / "web" / "pinned_save.js"
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(js_content, encoding="utf-8")
    return {
        "enabled": True,
        "slot": pinned_slot,
        "label": pinned_label,
        "source": str(pinned_save_path),
        "bytes": len(raw_text.encode("utf-8")),
    }


def transcode_ogg_to_mp3(ffmpeg: str, ogg_path: Path) -> tuple[str, int, int]:
    mp3_path = ogg_path.with_suffix(".mp3")
    if mp3_path.exists():
        raise FileExistsError(f"Target MP3 already exists for OGG: {mp3_path}")
    old_size = ogg_path.stat().st_size
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(ogg_path),
        "-vn",
        "-codec:a",
        "libmp3lame",
        "-q:a",
        "4",
        str(mp3_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg failed for {ogg_path.name}: {res.stderr.strip()}")
    if not mp3_path.is_file() or mp3_path.stat().st_size == 0:
        raise RuntimeError(f"ffmpeg produced empty MP3 for {ogg_path.name}")
    new_size = mp3_path.stat().st_size
    ogg_path.unlink()
    return ogg_path.stem, old_size, new_size


def convert_8bit_wav_to_16bit(ffmpeg: str, wav_path: Path) -> tuple[str, int, int] | None:
    with wave.open(str(wav_path), "rb") as w:
        sampwidth = w.getsampwidth()
    if sampwidth >= 2:
        return None
    old_bits = sampwidth * 8
    tmp_path = wav_path.with_suffix(".tmp16.wav")
    cmd = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        str(wav_path),
        "-vn",
        "-acodec",
        "pcm_s16le",
        str(tmp_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        if tmp_path.exists():
            tmp_path.unlink()
        raise RuntimeError(f"ffmpeg failed converting WAV {wav_path.name}: {res.stderr.strip()}")
    tmp_path.replace(wav_path)
    with wave.open(str(wav_path), "rb") as w:
        new_bits = w.getsampwidth() * 8
    if new_bits != 16:
        raise RuntimeError(f"Expected 16-bit WAV after conversion for {wav_path.name}, got {new_bits}-bit")
    return wav_path.name, old_bits, new_bits


def find_brotli() -> str | None:
    for cand in (shutil.which("brotli"), "/usr/local/bin/brotli", "/opt/homebrew/bin/brotli", "/usr/bin/brotli"):
        if cand and os.path.isfile(cand) and os.access(cand, os.X_OK):
            return cand
    return None


def _encode_one_avif(args: tuple[str, str, int, int, int]) -> tuple[str, int, int, bool]:
    """Worker process: encode a single PNG to AVIF with disk cache."""
    from PIL import Image

    png_str, cache_dir_str, quality, alpha_quality, speed = args
    png_path = Path(png_str)
    avif_path = png_path.with_suffix(".avif")
    raw_bytes = png_path.read_bytes()
    orig_size = len(raw_bytes)
    digest = hashlib.sha256(raw_bytes).hexdigest()[:16]
    cache_path = Path(cache_dir_str) / f"{digest}_q{quality}_aq{alpha_quality}_s{speed}.avif"

    cached = False
    if cache_path.is_file() and cache_path.stat().st_size > 0:
        avif_bytes = cache_path.read_bytes()
        cached = True
    else:
        im = Image.open(png_path)
        im.load()
        has_alpha = im.mode in ("RGBA", "LA") or ("transparency" in im.info)
        if has_alpha:
            rgba = im.convert("RGBA")
            alpha_min, _alpha_max = rgba.getchannel("A").getextrema()
            has_alpha = alpha_min < 255
            im = rgba if has_alpha else rgba.convert("RGB")
        else:
            im = im.convert("RGB")

        import io
        buf = io.BytesIO()
        if has_alpha:
            im.save(buf, "AVIF", quality=quality, alpha_quality=alpha_quality, speed=speed)
        else:
            im.save(buf, "AVIF", quality=quality, speed=speed)
        avif_bytes = buf.getvalue()
        if len(avif_bytes) == 0:
            raise RuntimeError(f"Empty AVIF output for {png_path}")
        tmp_cache = cache_path.with_suffix(f".tmp.{os.getpid()}.avif")
        tmp_cache.write_bytes(avif_bytes)
        tmp_cache.replace(cache_path)

    avif_path.write_bytes(avif_bytes)
    png_path.unlink()
    return png_path.name, orig_size, len(avif_bytes), cached


def compress_images_to_avif(
    dist_dir: Path,
    cache_dir: Path,
    quality: int,
    alpha_quality: int,
    speed: int,
    jobs: int,
) -> dict:
    """Convert all PNGs under dist/images/ and dist/scenes/ to AVIF and rewrite JS/CSS."""
    avif_cache = cache_dir / "avif"
    avif_cache.mkdir(parents=True, exist_ok=True)

    png_files: list[Path] = []
    for sub in ("images", "scenes"):
        sub_dir = dist_dir / sub
        if sub_dir.is_dir():
            png_files.extend(sorted(sub_dir.rglob("*.png")))

    total = len(png_files)
    orig_bytes = 0
    new_bytes = 0
    cache_hits = 0
    done = 0

    tasks = [(str(p), str(avif_cache), quality, alpha_quality, speed) for p in png_files]
    print(f"[avif] Encoding {total} PNGs (q={quality}, aq={alpha_quality}, speed={speed}, jobs={jobs})...", flush=True)
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        for _name, old_sz, new_sz, was_cached in pool.map(_encode_one_avif, tasks, chunksize=4):
            orig_bytes += old_sz
            new_bytes += new_sz
            if was_cached:
                cache_hits += 1
            done += 1
            if done % 200 == 0 or done == total:
                pct = (new_bytes / orig_bytes * 100) if orig_bytes else 0.0
                print(
                    f"[avif] {done}/{total} ({orig_bytes/1e6:.1f} MB -> {new_bytes/1e6:.1f} MB, {pct:.1f}%, cache={cache_hits})",
                    flush=True,
                )

    # Rewrite .png -> .avif in JS (skip external URLs like https://vuejs.org/...png)
    js_rewrites = 0
    for js_path in sorted((dist_dir / "assets").glob("index-*.js")):
        js_text = js_path.read_text(encoding="utf-8")
        def _rew_js(m: re.Match) -> str:
            nonlocal js_rewrites
            if m.group(1):  # external URL, keep as-is
                return m.group(0)
            js_rewrites += 1
            return ".avif"
        js_text = re.sub(r'(https?://[^\s"\'`]*?\.png)|\.png\b', _rew_js, js_text)
        # Verify no local .png paths remain in JS
        rem_local = [
            hit for hit in re.findall(r'["\'`]([^"\'`\n]*\.png)["\'`]', js_text)
            if not hit.startswith(("http://", "https://"))
        ]
        if rem_local:
            raise RuntimeError(f"Unrewritten local .png references in {js_path.name}: {rem_local[:10]}")
        js_path.write_text(js_text, encoding="utf-8")

    # Rewrite .png -> .avif in CSS
    css_rewrites = 0
    for css_path in sorted((dist_dir / "assets").glob("index-*.css")):
        css_text = css_path.read_text(encoding="utf-8")
        css_text, n = re.subn(r'(url\([^)]*?)\.png(["\']?\))', r'\1.avif\2', css_text)
        css_rewrites += n
        css_path.write_text(css_text, encoding="utf-8")

    return {
        "count": total,
        "orig_bytes": orig_bytes,
        "new_bytes": new_bytes,
        "cache_hits": cache_hits,
        "js_rewrites": js_rewrites,
        "css_rewrites": css_rewrites,
    }


def _recompress_one_mp3(args: tuple[str, str, str, int, int | None]) -> tuple[int, int, bool, bool]:
    ffmpeg, mp3_str, cache_dir_str, q_val, rate = args
    mp3_path = Path(mp3_str)
    raw = mp3_path.read_bytes()
    orig_size = len(raw)
    digest = hashlib.sha256(raw).hexdigest()[:16]
    rate_tag = f"_r{rate}" if rate else ""
    cache_path = Path(cache_dir_str) / f"{digest}_q{q_val}{rate_tag}.mp3"

    cached = False
    if cache_path.is_file() and cache_path.stat().st_size > 0:
        out_bytes = cache_path.read_bytes()
        cached = True
    else:
        tmp_out = cache_path.with_suffix(f".tmp.{os.getpid()}.mp3")
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(mp3_path), "-vn", "-codec:a", "libmp3lame", "-q:a", str(q_val),
        ]
        if rate:
            cmd.extend(["-ar", str(rate)])
        cmd.append(str(tmp_out))
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not tmp_out.is_file() or tmp_out.stat().st_size == 0:
            if tmp_out.exists():
                tmp_out.unlink()
            return orig_size, orig_size, False, False
        out_bytes = tmp_out.read_bytes()
        tmp_out.replace(cache_path)

    if len(out_bytes) < orig_size:
        mp3_path.write_bytes(out_bytes)
        return orig_size, len(out_bytes), True, cached
    return orig_size, orig_size, False, cached


def _recompress_one_bgm_m4a(args: tuple[str, str, str, str, str]) -> tuple[str, int, int, bool]:
    ffmpeg, mp3_str, cache_dir_str, codec, bitrate = args
    mp3_path = Path(mp3_str)
    m4a_path = mp3_path.with_suffix(".m4a")
    raw = mp3_path.read_bytes()
    orig_size = len(raw)
    digest = hashlib.sha256(raw).hexdigest()[:16]
    cache_path = Path(cache_dir_str) / f"{digest}_{codec}_{bitrate}.m4a"

    cached = False
    if cache_path.is_file() and cache_path.stat().st_size > 0:
        out_bytes = cache_path.read_bytes()
        cached = True
    else:
        tmp_out = cache_path.with_suffix(f".tmp.{os.getpid()}.m4a")
        cmd = [
            ffmpeg, "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(mp3_path), "-vn", "-c:a", codec, "-b:a", bitrate,
            "-movflags", "+faststart", str(tmp_out),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not tmp_out.is_file() or tmp_out.stat().st_size == 0:
            if tmp_out.exists():
                tmp_out.unlink()
            raise RuntimeError(f"ffmpeg {codec} failed for {mp3_path.name}: {res.stderr.strip()}")
        out_bytes = tmp_out.read_bytes()
        tmp_out.replace(cache_path)

    m4a_path.write_bytes(out_bytes)
    mp3_path.unlink()
    return mp3_path.stem, orig_size, len(out_bytes), cached


def _has_aac_at(ffmpeg: str) -> bool:
    res = subprocess.run([ffmpeg, "-hide_banner", "-encoders"], capture_output=True, text=True)
    return "aac_at" in res.stdout


def compress_audio_mp3(
    ffmpeg: str, dist_dir: Path, cache_dir: Path, bgm_q: int, se_q: int, jobs: int,
    bgm_codec: str = "m4a", bgm_bitrate: str = "48k",
) -> dict:
    """Recompress BGM (to AAC M4A or MP3) and SE MP3s with ffmpeg."""
    audio_cache = cache_dir / "audio"
    audio_cache.mkdir(parents=True, exist_ok=True)

    orig_bytes = 0
    new_bytes = 0
    replaced = 0
    cache_hits = 0
    bgm_stems: set[str] = set()

    bgm_files = sorted((dist_dir / "sounds" / "bgm").glob("*.mp3"))
    se_files = sorted((dist_dir / "sounds" / "se").glob("*.mp3"))

    if bgm_codec == "m4a":
        enc = "aac_at" if _has_aac_at(ffmpeg) else "aac"
        print(f"[audio] Encoding {len(bgm_files)} BGM -> M4A ({enc} {bgm_bitrate}) + {len(se_files)} SE MP3 (q={se_q} @22050Hz)...", flush=True)
        bgm_tasks = [(ffmpeg, str(p), str(audio_cache), enc, bgm_bitrate) for p in bgm_files]
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            for stem, old_sz, new_sz, was_cached in pool.map(_recompress_one_bgm_m4a, bgm_tasks):
                bgm_stems.add(stem)
                orig_bytes += old_sz
                new_bytes += new_sz
                replaced += 1
                if was_cached:
                    cache_hits += 1
        # Patch sounds.bgm manifest entries in JS bundle from type: "mp3" -> type: "m4a"
        for js_path in sorted((dist_dir / "assets").glob("index-*.js")):
            js_text = js_path.read_text(encoding="utf-8")
            m = re.search(r"(bgm\s*:\s*\{)(.*?)(\}\s*\})", js_text, re.DOTALL)
            if not m:
                raise RuntimeError(f"Could not find sounds.bgm block in {js_path.name}")
            bgm_block = m.group(2)
            bgm_block_new, n_bgm = re.subn(r'(type\s*:\s*)"mp3"', r'\1"m4a"', bgm_block)
            if n_bgm == 0:
                raise RuntimeError(f"No bgm mp3 entries patched in {js_path.name}")
            js_text = js_text[: m.start(2)] + bgm_block_new + js_text[m.end(2) :]
            js_path.write_text(js_text, encoding="utf-8")
        se_tasks = [(ffmpeg, str(p), str(audio_cache), se_q, 22050) for p in se_files]
    else:
        print(f"[audio] Recompressing {len(bgm_files)+len(se_files)} MP3s (bgm q={bgm_q}, se q={se_q} @22050Hz)...", flush=True)
        se_tasks = [(ffmpeg, str(p), str(audio_cache), bgm_q, None) for p in bgm_files] + [
            (ffmpeg, str(p), str(audio_cache), se_q, 22050) for p in se_files
        ]

    with ThreadPoolExecutor(max_workers=jobs) as pool:
        for old_sz, new_sz, did_replace, was_cached in pool.map(_recompress_one_mp3, se_tasks):
            orig_bytes += old_sz
            new_bytes += new_sz
            if did_replace:
                replaced += 1
            if was_cached:
                cache_hits += 1
    return {
        "total": len(bgm_files) + len(se_files),
        "replaced": replaced,
        "orig_bytes": orig_bytes,
        "new_bytes": new_bytes,
        "cache_hits": cache_hits,
        "bgm_codec": bgm_codec,
    }


def subset_fonts(dist_dir: Path, cache_dir: Path) -> dict:
    """Subset large CJK/JP fonts to characters actually used in the game bundle."""
    try:
        from fontTools import subset as ft_subset
    except ImportError:
        print("[fonts] fontTools not installed; skipping font subsetting", flush=True)
        return {"skipped": True, "orig_bytes": 0, "new_bytes": 0, "count": 0}

    font_cache = cache_dir / "fonts"
    font_cache.mkdir(parents=True, exist_ok=True)

    # Collect all Unicode codepoints present in game JS/CSS/HTML + ASCII + common symbols
    chars: set[str] = {chr(cp) for cp in range(0x20, 0x7F)}
    chars.update(chr(cp) for cp in range(0x3000, 0x3040))  # CJK punctuation
    chars.update(chr(cp) for cp in range(0xFF01, 0xFF60))  # Fullwidth forms
    for glob_pat in ("assets/*.js", "assets/*.css", "web/*.js", "index.html"):
        for fp in dist_dir.glob(glob_pat):
            if fp.is_file():
                chars.update(fp.read_text(encoding="utf-8", errors="ignore"))

    text_sig = hashlib.sha256("".join(sorted(chars)).encode("utf-8")).hexdigest()[:16]
    targets = [
        dist_dir / "fonts" / "SourceHanSansSC-Regular.otf",
        dist_dir / "fonts" / "SourceHanSansTC-Regular.otf",
        dist_dir / "fonts" / "MPLUSRounded1c-Light.ttf",
        dist_dir / "fonts" / "SourceSerif4-Italic-VariableFont_opsz,wght.ttf",
    ]
    orig_bytes = 0
    new_bytes = 0
    subsetted = 0
    unicodes = [ord(c) for c in chars]

    for font_path in targets:
        if not font_path.is_file():
            continue
        raw = font_path.read_bytes()
        old_sz = len(raw)
        orig_bytes += old_sz
        fhash = hashlib.sha256(raw).hexdigest()[:16]
        cache_path = font_cache / f"{font_path.stem}_{fhash}_{text_sig}{font_path.suffix}"
        if cache_path.is_file() and cache_path.stat().st_size > 0:
            out_bytes = cache_path.read_bytes()
        else:
            options = ft_subset.Options()
            options.layout_features = ["*"]
            options.name_IDs = ["*"]
            options.notdef_outline = True
            font = ft_subset.load_font(str(font_path), options)
            subsetter = ft_subset.Subsetter(options=options)
            subsetter.populate(unicodes=unicodes)
            subsetter.subset(font)
            tmp_out = cache_path.with_suffix(f".tmp.{os.getpid()}{font_path.suffix}")
            ft_subset.save_font(font, str(tmp_out), options)
            font.close()
            out_bytes = tmp_out.read_bytes()
            tmp_out.replace(cache_path)

        if len(out_bytes) < old_sz:
            font_path.write_bytes(out_bytes)
            new_bytes += len(out_bytes)
            subsetted += 1
            print(
                f"[fonts] {font_path.name}: {old_sz/1e6:.2f} MB -> {len(out_bytes)/1e6:.2f} MB ({len(out_bytes)/old_sz*100:.1f}%)",
                flush=True,
            )
        else:
            new_bytes += old_sz

    return {
        "skipped": False,
        "count": subsetted,
        "orig_bytes": orig_bytes,
        "new_bytes": new_bytes,
        "codepoints": len(unicodes),
    }


def precompress_brotli(dist_dir: Path) -> dict:
    """Generate brotli -q 11 (.br) sidecars for text & font assets (server.py serves them automatically)."""
    brotli_bin = find_brotli()
    if not brotli_bin:
        return {"skipped": True, "count": 0, "orig_bytes": 0, "br_bytes": 0}

    targets: list[Path] = []
    for pat in ("index.html", "assets/*.js", "assets/*.css", "web/*.js", "web/*.css", "fonts/*.otf", "fonts/*.ttf"):
        targets.extend(sorted(dist_dir.glob(pat)))

    orig_bytes = 0
    br_bytes = 0
    count = 0
    for fp in targets:
        if not fp.is_file():
            continue
        old_sz = fp.stat().st_size
        br_path = Path(str(fp) + ".br")
        res = subprocess.run([brotli_bin, "-q", "11", "-f", "-k", str(fp)], capture_output=True, text=True)
        if res.returncode == 0 and br_path.is_file():
            new_sz = br_path.stat().st_size
            if new_sz < old_sz * 0.98:
                orig_bytes += old_sz
                br_bytes += new_sz
                count += 1
            else:
                br_path.unlink()
    return {"skipped": False, "count": count, "orig_bytes": orig_bytes, "br_bytes": br_bytes}


def process_audio(ffmpeg: str, dist_dir: Path) -> dict:
    sounds_dir = dist_dir / "sounds"
    se_dir = sounds_dir / "se"
    if not se_dir.is_dir():
        raise FileNotFoundError(f"Expected SE audio directory missing: {se_dir}")

    ogg_files = sorted(sounds_dir.rglob("*.ogg"))
    wav_files = sorted(sounds_dir.rglob("*.wav"))

    to_transcode: list[Path] = []
    redundant_oggs: list[str] = []
    for ogg_path in ogg_files:
        if ogg_path.with_suffix(".mp3").is_file():
            # Sibling .mp3 already exists (e.g. sounds/bgm/chara5.ogg alongside chara5.mp3);
            # remove the unused .ogg without clobbering the game's active .mp3.
            redundant_oggs.append(ogg_path.relative_to(dist_dir).as_posix())
            ogg_path.unlink()
        else:
            to_transcode.append(ogg_path)

    converted_oggs: set[str] = set()
    ogg_old_bytes = 0
    ogg_new_bytes = 0

    max_workers = min(8, max(1, os.cpu_count() or 4))
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futures = [pool.submit(transcode_ogg_to_mp3, ffmpeg, p) for p in to_transcode]
        for fut in as_completed(futures):
            stem, old_sz, new_sz = fut.result()
            converted_oggs.add(stem)
            ogg_old_bytes += old_sz
            ogg_new_bytes += new_sz

    converted_wavs: list[tuple[str, int, int]] = []
    for wp in wav_files:
        info = convert_8bit_wav_to_16bit(ffmpeg, wp)
        if info is not None:
            converted_wavs.append(info)

    return {
        "ogg_stems": converted_oggs,
        "ogg_count": len(converted_oggs),
        "ogg_old_bytes": ogg_old_bytes,
        "ogg_new_bytes": ogg_new_bytes,
        "redundant_oggs": redundant_oggs,
        "wav_converted": converted_wavs,
    }


def patch_main_bundle(dist_dir: Path, converted_ogg_stems: set[str]) -> dict:
    assets_dir = dist_dir / "assets"
    candidates = sorted(assets_dir.glob("index-*.js"))
    if len(candidates) != 1:
        raise RuntimeError(
            f"Expected exactly 1 dist/assets/index-*.js bundle, found {len(candidates)}: {candidates}"
        )
    js_path = candidates[0]
    text = js_path.read_text(encoding="utf-8")

    # 1. Fix the 2 hardcoded root-absolute suit image paths
    abs_replacements = [
        ("/images/queens/suits/suit_h_l.png", "images/queens/suits/suit_h_l.png"),
        ("/images/queens/suits/suit_s_l.png", "images/queens/suits/suit_s_l.png"),
    ]
    total_abs_fixed = 0
    for old, new in abs_replacements:
        count = text.count(old)
        if count != 1:
            raise RuntimeError(
                f"Expected exactly 1 occurrence of '{old}' in {js_path.name}, found {count}"
            )
        text = text.replace(old, new)
        total_abs_fixed += count
    if total_abs_fixed != 2:
        raise RuntimeError(f"Expected 2 root-absolute path fixes, got {total_abs_fixed}")

    # 2. Rewrite sounds.se entries from type: "ogg" -> type: "mp3"
    # Match entries of form: <key>: { type: "ogg", ... }
    se_ogg_pattern = re.compile(
        r'(\b([A-Za-z0-9_]+)\s*:\s*\{\s*type\s*:\s*)"ogg"(\s*,)'
    )
    patched_se_keys: list[str] = []

    def _replace_se_ogg(match: re.Match) -> str:
        key = match.group(2)
        if key not in converted_ogg_stems:
            raise RuntimeError(
                f"JS sound manifest references OGG key '{key}', which was not found/transcoded on disk"
            )
        patched_se_keys.append(key)
        return f'{match.group(1)}"mp3"{match.group(3)}'

    text, replaced_count = se_ogg_pattern.subn(_replace_se_ogg, text)
    if replaced_count == 0:
        raise RuntimeError("No SE `type: \"ogg\"` entries were patched in JS bundle")

    # Also catch any literal .ogg paths if present
    leftover_ogg_literals = re.findall(r'["\'`][^"\'`\n]*\.ogg["\'`]|["\']ogg["\']', text)
    if leftover_ogg_literals:
        raise RuntimeError(
            f"Unexpected leftover .ogg references in {js_path.name}: {leftover_ogg_literals[:5]}"
        )

    js_path.write_text(text, encoding="utf-8")
    return {
        "bundle": js_path.name,
        "abs_paths_fixed": total_abs_fixed,
        "se_ogg_patched": replaced_count,
        "se_ogg_keys": patched_se_keys,
    }


def patch_index_html(dist_dir: Path, icon_path: Path | None, has_pinned_save: bool = False) -> dict:
    html_path = dist_dir / "index.html"
    if not html_path.is_file():
        raise FileNotFoundError(f"Missing {html_path}")
    html = html_path.read_text(encoding="utf-8")

    # Copy favicon if available to prevent /favicon.ico 404
    favicon_copied = False
    if icon_path and icon_path.is_file():
        dst_favicon = dist_dir / "favicon.png"
        shutil.copy2(icon_path, dst_favicon)
        dst_favicon.chmod(0o644)
        favicon_tag = '<link rel="icon" type="image/png" href="./favicon.png" />'
        favicon_copied = True
    else:
        favicon_tag = '<link rel="icon" href="data:," />'

    # 1. Replace CSP meta tag
    csp_pattern = re.compile(
        r'<meta\b[^>]*http-equiv\s*=\s*["\']Content-Security-Policy["\'][^>]*/>',
        re.IGNORECASE | re.DOTALL,
    )
    html, csp_count = csp_pattern.subn(CSP_META, html)
    if csp_count != 1:
        raise RuntimeError(f"Expected exactly 1 CSP meta tag in index.html, replaced {csp_count}")
    if "jyllsarta.net" in html:
        raise RuntimeError("jyllsarta.net still present in index.html after CSP replacement")

    # 2. Inject viewport + favicon + shell.css + shim.js BEFORE game module script
    module_pattern = re.compile(
        r'(\s*)(<script\b[^>]*\btype\s*=\s*["\']module["\'][^>]*></script>)',
        re.IGNORECASE,
    )
    m = module_pattern.search(html)
    if not m:
        raise RuntimeError("Could not locate game <script type=\"module\"> tag in index.html")

    indent = m.group(1)
    if "\n" in indent:
        line_indent = indent.rsplit("\n", 1)[-1]
    else:
        line_indent = "    "
    module_tag = m.group(2)

    pre_tags = [
        '<meta name="viewport" content="width=device-width, initial-scale=1.0" />',
        favicon_tag,
        '<link rel="stylesheet" href="./web/shell.css" />',
    ]
    if has_pinned_save:
        pre_tags.append('<script src="./web/pinned_save.js"></script>')
    pre_tags.append('<script src="./web/shim.js"></script>')
    post_tags = [
        '<script defer src="./web/shell.js"></script>',
    ]
    replacement = (
        "\n"
        + "\n".join(f"{line_indent}{tag}" for tag in pre_tags)
        + f"\n{line_indent}{module_tag}\n"
        + "\n".join(f"{line_indent}{tag}" for tag in post_tags)
    )
    html = html[: m.start()] + replacement + html[m.end() :]
    html_path.write_text(html, encoding="utf-8")

    # Verify ordering
    shim_pos = html.find("./web/shim.js")
    mod_pos = html.find("./assets/index-")
    shell_pos = html.find("./web/shell.js")
    if not (0 <= shim_pos < mod_pos < shell_pos):
        raise RuntimeError(
            f"Script injection order check failed: shim={shim_pos}, module={mod_pos}, shell={shell_pos}"
        )

    return {"favicon_copied": favicon_copied}


def validate_dist(dist_dir: Path, allow_missing_web: bool) -> dict:
    """Self-check built dist/ for missing assets, leftover .ogg / junk files, and WAV bit depth."""
    errors: list[str] = []

    # 1. Check 0 .ogg and 0 junk files anywhere in dist/
    leftover_ogg = []
    leftover_junk = []
    bad_wavs = []
    total_files = 0
    total_bytes = 0

    for root, _dirs, files in os.walk(dist_dir):
        for fn in files:
            p = Path(root) / fn
            rel = p.relative_to(dist_dir).as_posix()
            total_files += 1
            total_bytes += p.stat().st_size
            if fn in SKIP_FILENAMES:
                leftover_junk.append(rel)
            if p.suffix.lower() == ".ogg":
                leftover_ogg.append(rel)
            if p.suffix.lower() == ".wav":
                with wave.open(str(p), "rb") as w:
                    if w.getsampwidth() != 2:
                        bad_wavs.append(f"{rel} ({w.getsampwidth() * 8}-bit)")

    if leftover_ogg:
        errors.append(f"Leftover .ogg files in dist/: {leftover_ogg}")
    if leftover_junk:
        errors.append(f"Leftover junk files in dist/: {leftover_junk}")
    if bad_wavs:
        errors.append(f"Non-16-bit WAV files in dist/: {bad_wavs}")

    # 2. Check index.html references
    html = (dist_dir / "index.html").read_text(encoding="utf-8")
    for ref in re.findall(r'(?:src|href)\s*=\s*["\'](\./[^"\']+)["\']', html):
        if allow_missing_web and ref.startswith("./web/"):
            continue
        target = dist_dir / ref[2:]
        if not target.is_file():
            errors.append(f"index.html references missing file: {ref}")

    # 3. Check CSS url(...) references (relative to dist/assets/)
    css_files = sorted((dist_dir / "assets").glob("index-*.css"))
    css_checked = 0
    for css_path in css_files:
        css = css_path.read_text(encoding="utf-8")
        for url in set(m.group(1).strip("'\"") for m in re.finditer(r"url\(([^)]+)\)", css)):
            if url.startswith(("data:", "http://", "https://", "#")):
                continue
            target = (css_path.parent / url).resolve()
            css_checked += 1
            if not target.is_file():
                errors.append(f"{css_path.name} url({url}) -> missing {target}")

    # 4. Check JS bundle: no root-absolute asset paths, all sound manifest entries & literal paths exist
    js_files = sorted((dist_dir / "assets").glob("index-*.js"))
    js_sound_checked = 0
    js_literal_checked = 0
    for js_path in js_files:
        js = js_path.read_text(encoding="utf-8")

        # Root-absolute asset paths check
        abs_hits = re.findall(
            r'["\'`](/+(?:images|sounds|scenes|fonts|assets)/[^"\'`\n]+)["\'`]', js
        )
        if abs_hits:
            errors.append(f"{js_path.name} still contains root-absolute paths: {abs_hits}")

        # Literal asset paths check
        lit_refs = set(
            re.findall(
                r'["\'`]((?:images|scenes|sounds|fonts)/[^"\'`${}\n]+?\.(?:png|avif|gif|mp3|ogg|wav|otf|ttf|svg|jpg|webp))["\'`]',
                js,
            )
        )
        for ref in sorted(lit_refs):
            js_literal_checked += 1
            if not (dist_dir / ref).is_file():
                errors.append(f"{js_path.name} references missing asset: {ref}")

        # Parse sounds.se and sounds.bgm manifests
        sounds_block_match = re.search(
            r"sounds\s*:\s*\{\s*se\s*:\s*\{(.*?)\}\s*,\s*bgm\s*:\s*\{(.*?)\}\s*\}",
            js,
            re.DOTALL,
        )
        if not sounds_block_match:
            errors.append(f"Could not locate sounds.se / sounds.bgm manifest in {js_path.name}")
        else:
            entry_pat = re.compile(r'([A-Za-z0-9_]+)\s*:\s*\{\s*type\s*:\s*"([a-z0-9]+)"')
            for category, block in (
                ("se", sounds_block_match.group(1)),
                ("bgm", sounds_block_match.group(2)),
            ):
                entries = entry_pat.findall(block)
                if not entries:
                    errors.append(f"Empty sounds.{category} manifest parsed from {js_path.name}")
                for key, ext in entries:
                    js_sound_checked += 1
                    if ext == "ogg":
                        errors.append(f"sounds.{category}.{key} still uses type 'ogg'")
                    target = dist_dir / "sounds" / category / f"{key}.{ext}"
                    if not target.is_file():
                        errors.append(
                            f"sounds.{category}.{key} references missing file: sounds/{category}/{key}.{ext}"
                        )

    if errors:
        msg = "\n  - ".join(errors)
        raise RuntimeError(f"dist/ validation failed with {len(errors)} error(s):\n  - {msg}")

    return {
        "total_files": total_files,
        "total_bytes": total_bytes,
        "css_urls_verified": css_checked,
        "js_sounds_verified": js_sound_checked,
        "js_literals_verified": js_literal_checked,
    }


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Build browser-ready static web distribution for Queens Casino."
    )
    p.add_argument(
        "--source",
        type=Path,
        default=DEFAULT_RENDERER_DIR,
        help=f"Path to unpacked renderer directory (default: {DEFAULT_RENDERER_DIR})",
    )
    p.add_argument(
        "--asar",
        type=Path,
        default=None,
        help="Optional path to Electron app.asar; extracts out/renderer/ directly instead of using --source",
    )
    p.add_argument(
        "--web-dir",
        type=Path,
        default=DEFAULT_WEB_DIR,
        help=f"Directory containing shim.js, shell.js, shell.css (default: {DEFAULT_WEB_DIR})",
    )
    p.add_argument(
        "--out",
        type=Path,
        default=DEFAULT_DIST_DIR,
        help=f"Output dist directory (default: {DEFAULT_DIST_DIR})",
    )
    p.add_argument(
        "--icon",
        type=Path,
        default=DEFAULT_ICON_PATH,
        help=f"Optional PNG icon to copy as favicon.png (default: {DEFAULT_ICON_PATH})",
    )
    p.add_argument(
        "--ffmpeg",
        type=str,
        default=None,
        help="Explicit path to ffmpeg binary",
    )
    p.add_argument(
        "--allow-missing-web",
        action="store_true",
        help="Allow building when web/shim.js|shell.js|shell.css are not yet present (for pipeline testing)",
    )
    p.add_argument(
        "--pinned-save",
        type=Path,
        default=DEFAULT_PINNED_SAVE,
        help=f"Optional PC save JSON to pin as read-only slot (default: {DEFAULT_PINNED_SAVE} if present)",
    )
    p.add_argument(
        "--pinned-slot",
        type=str,
        default=DEFAULT_PINNED_SLOT,
        help=f"Target slot filename for --pinned-save (default: {DEFAULT_PINNED_SLOT})",
    )
    p.add_argument(
        "--pinned-label",
        type=str,
        default=DEFAULT_PINNED_LABEL,
        help=f"Display label for the pinned save slot (default: {DEFAULT_PINNED_LABEL})",
    )
    p.add_argument(
        "--no-pinned-save",
        action="store_true",
        help="Disable embedding a pinned PC save into dist/web/pinned_save.js",
    )
    p.add_argument(
        "--no-compress",
        action="store_true",
        help="Skip AVIF image compression, MP3 recompression, font subsetting, and Brotli pre-compression",
    )
    p.add_argument(
        "--avif-quality",
        type=int,
        default=55,
        help="AVIF color quality (default: 55, aligned with softpal)",
    )
    p.add_argument(
        "--avif-alpha-quality",
        type=int,
        default=80,
        help="AVIF alpha quality (default: 80, aligned with softpal)",
    )
    p.add_argument(
        "--avif-speed",
        type=int,
        default=4,
        help="AVIF encoder speed 0..10 (default: 4, aligned with softpal; 0=max compression)",
    )
    p.add_argument(
        "--bgm-codec",
        choices=("m4a", "mp3"),
        default="m4a",
        help="BGM compression format (default: m4a AAC 48k; mp3 keeps MP3)",
    )
    p.add_argument(
        "--bgm-bitrate",
        type=str,
        default="48k",
        help="Target bitrate for M4A BGM encoding (default: 48k)",
    )
    p.add_argument(
        "--bgm-q",
        type=int,
        default=6,
        help="ffmpeg libmp3lame -q:a for BGM MP3 recompression when --bgm-codec mp3 (default: 6)",
    )
    p.add_argument(
        "--se-q",
        type=int,
        default=7,
        help="ffmpeg libmp3lame -q:a for SE MP3 recompression at 22050Hz (default: 7)",
    )
    p.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE_DIR,
        help=f"Disk cache directory for compressed assets (default: {DEFAULT_CACHE_DIR})",
    )
    p.add_argument(
        "--jobs",
        type=int,
        default=min(10, max(1, (os.cpu_count() or 4) - 2)),
        help="Parallel worker count for AVIF/audio compression",
    )
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    ffmpeg = find_ffmpeg(args.ffmpeg)

    tmp_ctx = tempfile.TemporaryDirectory(prefix="queens_asar_") if args.asar else None
    try:
        if args.asar:
            assert tmp_ctx is not None
            renderer_src = extract_renderer_from_asar(args.asar.resolve(), Path(tmp_ctx.name))
        else:
            renderer_src = args.source.resolve()

        dist_dir = args.out.resolve()
        web_dir = args.web_dir.resolve()
        icon_path = args.icon.resolve() if args.icon else None

        copied, skipped = copy_renderer_tree(renderer_src, dist_dir)
        web_copied = copy_web_assets(web_dir, dist_dir, args.allow_missing_web)
        pinned_path = None if args.no_pinned_save else (args.pinned_save.resolve() if args.pinned_save else None)
        pinned_info = write_pinned_save_script(
            dist_dir, pinned_path, args.pinned_slot, args.pinned_label
        )
        audio_info = process_audio(ffmpeg, dist_dir)
        js_info = patch_main_bundle(dist_dir, audio_info["ogg_stems"])
        html_info = patch_index_html(dist_dir, icon_path, has_pinned_save=pinned_info["enabled"])

        avif_info = None
        mp3_info = None
        font_info = None
        br_info = None
        if not args.no_compress:
            cache_dir = args.cache_dir.resolve()
            avif_info = compress_images_to_avif(
                dist_dir, cache_dir, args.avif_quality, args.avif_alpha_quality, args.avif_speed, args.jobs
            )
            mp3_info = compress_audio_mp3(
                ffmpeg, dist_dir, cache_dir, args.bgm_q, args.se_q, args.jobs,
                bgm_codec=args.bgm_codec, bgm_bitrate=args.bgm_bitrate,
            )
            font_info = subset_fonts(dist_dir, cache_dir)
            br_info = precompress_brotli(dist_dir)

        val_info = validate_dist(dist_dir, args.allow_missing_web)

        unreferenced_oggs = sorted(
            audio_info["ogg_stems"] - set(js_info["se_ogg_keys"])
        )

        print("\n=== Queens Casino Web Build Summary ===")
        print(f"Output dir          : {dist_dir}")
        print(f"Renderer files      : {copied} copied, {skipped} skipped (desktop.ini/junk)")
        print(f"Web runtime files   : {', '.join(web_copied) if web_copied else '(none)'}")
        if pinned_info["enabled"]:
            print(
                f"Pinned PC save      : {pinned_info['slot']} ({pinned_info['label']}, "
                f"{pinned_info['bytes']} B from {pinned_info['source']})"
            )
        print(f"Favicon             : {'favicon.png copied' if html_info['favicon_copied'] else 'data:, placeholder'}")
        print(f"JS bundle patched   : {js_info['bundle']}")
        print(f"  Abs paths fixed   : {js_info['abs_paths_fixed']} (suit_h_l.png, suit_s_l.png)")
        print(f"  SE manifest ogg->mp3: {js_info['se_ogg_patched']} entries")
        print(
            f"Audio transcoded    : {audio_info['ogg_count']} .ogg -> .mp3 "
            f"({audio_info['ogg_old_bytes'] / 1024:.1f} KB -> {audio_info['ogg_new_bytes'] / 1024:.1f} KB)"
        )
        if unreferenced_oggs:
            print(f"  Extra disk-only .ogg also converted: {', '.join(unreferenced_oggs)}")
        if audio_info["redundant_oggs"]:
            print(
                f"  Redundant .ogg removed (sibling .mp3 kept): {', '.join(audio_info['redundant_oggs'])}"
            )
        if audio_info["wav_converted"]:
            wav_desc = ", ".join(
                f"{name} ({old}b->{new}b)" for name, old, new in audio_info["wav_converted"]
            )
            print(f"WAV upgraded        : {wav_desc}")
        else:
            print("WAV upgraded        : 0 (all already >=16-bit)")
        if avif_info is not None:
            print(
                f"AVIF images         : {avif_info['count']} PNG -> AVIF "
                f"({avif_info['orig_bytes']/1e6:.2f} MB -> {avif_info['new_bytes']/1e6:.2f} MB, "
                f"{avif_info['new_bytes']/max(1,avif_info['orig_bytes'])*100:.1f}%, "
                f"JS={avif_info['js_rewrites']}, CSS={avif_info['css_rewrites']}, cache={avif_info['cache_hits']})"
            )
        if mp3_info is not None:
            print(
                f"MP3 recompressed    : {mp3_info['replaced']}/{mp3_info['total']} smaller "
                f"({mp3_info['orig_bytes']/1e6:.2f} MB -> {mp3_info['new_bytes']/1e6:.2f} MB, "
                f"{mp3_info['new_bytes']/max(1,mp3_info['orig_bytes'])*100:.1f}%)"
            )
        if font_info is not None and not font_info["skipped"]:
            print(
                f"Fonts subsetted     : {font_info['count']} fonts ({font_info['codepoints']} codepoints, "
                f"{font_info['orig_bytes']/1e6:.2f} MB -> {font_info['new_bytes']/1e6:.2f} MB)"
            )
        if br_info is not None and not br_info["skipped"]:
            print(
                f"Brotli -q 11 (.br)  : {br_info['count']} files "
                f"({br_info['orig_bytes']/1e6:.2f} MB -> {br_info['br_bytes']/1e6:.2f} MB)"
            )
        print(
            f"Validation PASSED   : {val_info['total_files']} files "
            f"({val_info['total_bytes'] / 1024 / 1024:.2f} MB), "
            f"0 .ogg, 0 junk, "
            f"{val_info['js_sounds_verified']} sounds / "
            f"{val_info['js_literals_verified']} JS literals / "
            f"{val_info['css_urls_verified']} CSS urls verified"
        )
        return 0
    finally:
        if tmp_ctx is not None:
            tmp_ctx.cleanup()


if __name__ == "__main__":
    sys.exit(main())
