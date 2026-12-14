#!/usr/bin/env python3
"""Encode surviving BS1/BS2 Graphics to AVIF + AVFD differential overlays.

AVFD binary format (decoded natively by our self-compiled URGE WASM):
  0x00  4B   "AVFD"
  0x04  u32  base_path_len (LE, UTF-8 relative path e.g. "Graphics/Pictures/001-1.avif")
  0x08  ...  base_path bytes (UTF-8)
  ...   ...  diff AVIF bytes (RGBA overlay: alpha=255 on 2px-dilated changed pixels,
             alpha=0 elsewhere, transparent RGB bled from nearest opaque pixel)

Rules:
- Single-generation encoding from untouched *-staged PNG originals.
- Only processes files whose stem survived pruning in *-compressed.
- Strict min-size guarantee: replaces existing .webp/.png with .avfd or .avif ONLY
  when strictly smaller; removes the superseded .webp/.png on replacement.
"""
import argparse
import collections
import concurrent.futures
import os
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from PIL import Image

CRISP_DIRS = {"system", "characters", "tilesets"}
DELTA_DIRS = {"pictures", "battlers"}


def dilate_mask(m: np.ndarray, iters: int = 2) -> np.ndarray:
    for _ in range(iters):
        m2 = m.copy()
        m2[1:, :] |= m[:-1, :]
        m2[:-1, :] |= m[1:, :]
        m2[:, 1:] |= m[:, :-1]
        m2[:, :-1] |= m[:, 1:]
        m = m2
    return m


def bleed_transparent(rgba: np.ndarray) -> np.ndarray:
    """Fill RGB of alpha==0 pixels with nearest opaque pixel to prevent AVIF edge bleeding."""
    op = rgba[:, :, 3] >= 128
    if not op.any() or op.all():
        return rgba
    try:
        from scipy import ndimage  # noqa: PLC0415
        idx = ndimage.distance_transform_edt(~op, return_distances=False, return_indices=True)
        out = rgba.copy()
        out[:, :, :3] = rgba[tuple(idx)][:, :, :3]
        return out
    except ImportError:
        out = rgba.copy()
        for _ in range(4):
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                shifted = np.roll(np.roll(out, dy, axis=0), dx, axis=1)
                src_op = shifted[:, :, 3] >= 128
                take = (~(out[:, :, 3] >= 128)) & src_op
                out[take, :3] = shifted[take, :3]
        return out


def encode_avif_bytes(src_png: Path, speed: int, q: int, qalpha: int) -> bytes | None:
    with tempfile.NamedTemporaryFile(suffix=".avif", delete=False) as tf:
        tmp_path = Path(tf.name)
    try:
        cmd = [
            "avifenc", "--jobs", "1", "-s", str(speed),
            "-q", str(q), "--qalpha", str(qalpha),
            str(src_png), str(tmp_path),
        ]
        r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if r.returncode == 0 and tmp_path.is_file() and tmp_path.stat().st_size > 0:
            return tmp_path.read_bytes()
        return None
    finally:
        if tmp_path.exists():
            tmp_path.unlink()


def encode_rgba_avif(rgba: np.ndarray, speed: int, q: int, qalpha: int) -> bytes | None:
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as pf:
        png_path = Path(pf.name)
    try:
        Image.fromarray(rgba, "RGBA").save(png_path, "PNG", compress_level=1)
        return encode_avif_bytes(png_path, speed, q, qalpha)
    finally:
        if png_path.exists():
            png_path.unlink()


def build_avfd(base_rel_posix: str, diff_avif: bytes) -> bytes:
    nb = base_rel_posix.encode("utf-8")
    return b"AVFD" + struct.pack("<I", len(nb)) + nb + diff_avif


def find_existing_in_comp(comp_dir: Path, rel_dir: str, stem: str) -> Path | None:
    d = comp_dir / rel_dir
    if not d.is_dir():
        return None
    for ext in (".avfd", ".avif", ".webp", ".png"):
        cand = d / (stem + ext)
        if cand.is_file():
            return cand
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--staged", type=Path, required=True)
    ap.add_argument("--comp", type=Path, required=True)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--speed", type=int, default=4)
    args = ap.parse_args()

    staged = args.staged.resolve()
    comp = args.comp.resolve()
    t0 = time.time()

    # Collect surviving Graphics PNGs in staged
    items: list[tuple[str, str, Path, Path]] = []  # (rel_dir, stem, staged_png, existing_comp)
    for png in sorted((staged / "Graphics").rglob("*.png")):
        rel_dir = png.parent.relative_to(staged).as_posix()
        existing = find_existing_in_comp(comp, rel_dir, png.stem)
        if existing is None:
            continue  # was pruned
        items.append((rel_dir, png.stem, png, existing))

    print(f"[avfd] {comp.name}: {len(items)} surviving Graphics images, speed={args.speed}, workers={args.workers}", flush=True)

    # Phase 1: detect differential chains inside Pictures/ & Battlers/
    # Map (rel_dir, stem) -> base_stem (if delta candidate)
    delta_parent: dict[tuple[str, str], tuple[str, Path]] = {}
    by_dir_dim: dict[tuple[str, int, int], list[tuple[str, Path]]] = collections.defaultdict(list)
    for rel_dir, stem, png, _ in items:
        sub = rel_dir.split("/")[1].lower() if "/" in rel_dir else ""
        if sub not in DELTA_DIRS:
            continue
        try:
            with Image.open(png) as im:
                if im.width * im.height >= 40000:
                    by_dir_dim[(rel_dir, im.width, im.height)].append((stem, png))
        except Exception:
            pass

    for (rel_dir, _w, _h), group in by_dir_dim.items():
        if len(group) < 2:
            continue
        group.sort(key=lambda x: x[0])
        base_stem, base_png = group[0]
        base_arr = np.array(Image.open(base_png).convert("RGBA"), dtype=np.int16)
        for stem, png in group[1:]:
            arr = np.array(Image.open(png).convert("RGBA"), dtype=np.int16)
            diff_ratio = float(np.mean(np.any(np.abs(arr - base_arr) > 4, axis=2)))
            if diff_ratio < 0.35:
                delta_parent[(rel_dir, stem)] = (base_stem, base_png)
            else:
                # Start a new base for subsequent siblings
                base_stem, base_png, base_arr = stem, png, arr

    print(f"[avfd] detected {len(delta_parent)} delta candidates across Pictures/Battlers", flush=True)

    # Ensure all base images are encoded FIRST so their exact final extension (.avif/.webp/.png) is known!
    base_keys = {(rd, bs) for (rd, _), (bs, _) in delta_parent.items()}
    stage1_items = [it for it in items if (it[0], it[1]) not in delta_parent]
    stage2_items = [it for it in items if (it[0], it[1]) in delta_parent]

    stats = collections.defaultdict(lambda: [0, 0, 0])  # count, before, after

    def encode_standalone(it: tuple[str, str, Path, Path]):
        rel_dir, stem, png, existing = it
        before = existing.stat().st_size
        if existing.suffix.lower() == ".avif":
            return ("avif_cached", before, before)
        sub = rel_dir.split("/")[1].lower() if "/" in rel_dir else ""
        q = 65 if sub in CRISP_DIRS else 58
        qa = 95 if sub in CRISP_DIRS else 85
        avif_bytes = encode_avif_bytes(png, args.speed, q, qa)
        if avif_bytes and len(avif_bytes) < before:
            dst = comp / rel_dir / (stem + ".avif")
            dst.write_bytes(avif_bytes)
            if existing != dst and existing.exists():
                existing.unlink()
            return ("avif", before, len(avif_bytes))
        return ("kept", before, before)

    def encode_delta(it: tuple[str, str, Path, Path]):
        rel_dir, stem, png, existing = it
        before = existing.stat().st_size
        if existing.suffix.lower() == ".avfd":
            return ("avfd_cached", before, before)
        base_stem, base_png = delta_parent[(rel_dir, stem)]
        base_comp = find_existing_in_comp(comp, rel_dir, base_stem)
        if base_comp is None:
            return encode_standalone(it)
        base_rel = base_comp.relative_to(comp).as_posix()

        # Encode standalone AVIF first as baseline
        standalone = encode_avif_bytes(png, args.speed, 58, 85)
        best_kind = "kept"
        best_bytes = None
        best_size = before
        if standalone and len(standalone) < best_size:
            best_kind = "avif"
            best_bytes = standalone
            best_size = len(standalone)

        # Compute alpha-masked diff overlay against base_png
        base_rgba = np.array(Image.open(base_png).convert("RGBA"), dtype=np.int16)
        cur_rgba = np.array(Image.open(png).convert("RGBA"), dtype=np.int16)
        changed = np.any(np.abs(cur_rgba - base_rgba) > 4, axis=2)
        if changed.any():
            mask = dilate_mask(changed, 2)
            diff_rgba = np.zeros_like(cur_rgba, dtype=np.uint8)
            diff_rgba[mask] = cur_rgba[mask].astype(np.uint8)
            # Keep original alpha where changed, force 0 where unchanged
            diff_rgba[~mask, 3] = 0
            diff_rgba = bleed_transparent(diff_rgba)
            diff_avif = encode_rgba_avif(diff_rgba, args.speed, 62, 95)
            if diff_avif:
                avfd_bytes = build_avfd(base_rel, diff_avif)
                if len(avfd_bytes) < best_size:
                    best_kind = "avfd"
                    best_bytes = avfd_bytes
                    best_size = len(avfd_bytes)

        if best_bytes is not None:
            ext = ".avfd" if best_kind == "avfd" else ".avif"
            dst = comp / rel_dir / (stem + ext)
            dst.write_bytes(best_bytes)
            if existing != dst and existing.exists():
                existing.unlink()
            return (best_kind, before, best_size)
        return ("kept", before, before)

    done = 0
    total = len(items)
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        for kind, b, a in ex.map(encode_standalone, stage1_items):
            stats[kind][0] += 1; stats[kind][1] += b; stats[kind][2] += a
            done += 1
            if done % 300 == 0 or done == len(stage1_items):
                print(f"  [stage1 {done}/{total}] {time.time()-t0:.1f}s", flush=True)
        for kind, b, a in ex.map(encode_delta, stage2_items):
            stats[kind][0] += 1; stats[kind][1] += b; stats[kind][2] += a
            done += 1
            if done % 150 == 0 or done == total:
                print(f"  [stage2 {done}/{total}] {time.time()-t0:.1f}s", flush=True)

    tot_b = sum(v[1] for v in stats.values())
    tot_a = sum(v[2] for v in stats.values())
    print(f"\n=== AVIF+AVFD SUMMARY ({comp.name}, {time.time()-t0:.1f}s) ===")
    for k, (cnt, sb, db) in sorted(stats.items()):
        r = (1 - db / sb) * 100 if sb else 0
        print(f"  {k:12s}: {cnt:4d} files | {sb/1048576:6.2f} MiB -> {db/1048576:6.2f} MiB (-{r:.1f}%)")
    r_tot = (1 - tot_a / tot_b) * 100 if tot_b else 0
    print(f"  TOTAL GFX   : {total:4d} files | {tot_b/1048576:6.2f} MiB -> {tot_a/1048576:6.2f} MiB (-{r_tot:.1f}%)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
