#!/usr/bin/env python3
"""Multi-device work-stealing AVIF (speed=0) + AVFD/AVFP + Ogg Vorbis compressor
for RPG Maker MZ (Almiocion).

Workers:
  - local Mac (Pillow AVIF)
  - Windows 192.168.1.3 (C:\\tmp\\py313\\python.exe, Pillow AVIF)
  - Mac mini 192.168.1.116 (/opt/homebrew/bin/avifenc, native libaom)
  - NAS fnos (PYTHONPATH=/tmp/xq_py python3, Pillow AVIF)

Outputs:
  - compress_cache/avif_s0/<task_id>.avif
  - compress_cache/manifest.json  (maps rel_path -> standalone avif | avfp | avfd | alias | raw)
  - compress_cache/audio/<rel_path>  (re-encoded compact Ogg Vorbis)
"""
from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path("/Users/bemly/Projects/webgame/RMMZ/almiocion")
STAGED = ROOT / "staged"
CACHE = ROOT / "compress_cache"

CRISP_DIRS = {"system", "characters", "tilesets", "sv_actors", "sv_enemies"}
DELTA_DIRS = {"pictures", "enemies", "faces", "parallaxes", "battlebacks1", "battlebacks2"}

REMOTE_PIL_PY = r'''
import json, sys
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor
from PIL import Image

in_dir = Path(sys.argv[1])
out_dir = Path(sys.argv[2])
jobs = int(sys.argv[3])
out_dir.mkdir(parents=True, exist_ok=True)
meta = json.loads((in_dir / "tasks.json").read_text("utf-8"))

def enc(item):
    tid, q, aq, spd = item
    p = in_dir / f"{tid}.png"
    out = out_dir / f"{tid}.avif"
    with Image.open(p) as im:
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            out_im = rgba.convert("RGB") if rgba.getchannel("A").getextrema() == (255, 255) else rgba
        elif im.mode != "RGB":
            out_im = im.convert("RGB")
        else:
            out_im = im.copy()
        out_im.save(out, format="AVIF", quality=q, alpha_quality=aq, speed=spd)
    return 1

if __name__ == "__main__":
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(enc, meta))
'''

REMOTE_AVIFENC_PY = r'''
import json, subprocess, sys
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

in_dir = Path(sys.argv[1])
out_dir = Path(sys.argv[2])
jobs = int(sys.argv[3])
avifenc = sys.argv[4]
out_dir.mkdir(parents=True, exist_ok=True)
meta = json.loads((in_dir / "tasks.json").read_text("utf-8"))

def enc(item):
    tid, q, aq, spd = item
    p = in_dir / f"{tid}.png"
    out = out_dir / f"{tid}.avif"
    cmd = [avifenc, "--jobs", "1", "-s", str(spd), "-q", str(q), "--qalpha", str(aq), str(p), str(out)]
    r = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if r.returncode != 0 or not out.is_file():
        raise RuntimeError(f"avifenc failed on {tid}")
    return 1

if __name__ == "__main__":
    with ThreadPoolExecutor(max_workers=jobs) as pool:
        list(pool.map(enc, meta))
'''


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
    op = rgba[:, :, 3] >= 128
    if not op.any() or op.all():
        return rgba
    try:
        from scipy import ndimage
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


def prepare_image_tasks(speed: int) -> tuple[dict, list[tuple[str, str, int, int, int]]]:
    """Build manifest & list of (task_id, png_path, q, aq, speed) to encode."""
    patch_dir = CACHE / "patches_png"
    patch_dir.mkdir(parents=True, exist_ok=True)
    avif_dir = CACHE / f"avif_s{speed}"
    avif_dir.mkdir(parents=True, exist_ok=True)

    img_root = STAGED / "img"
    all_imgs = sorted(
        p for p in img_root.rglob("*")
        if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg")
    )
    print(f"[prep] Scanning {len(all_imgs)} images in staged/img/ ...", flush=True)

    # Phase 1: group delta candidates by (subdir, width, height)
    by_dir_dim = collections.defaultdict(list)
    dims = {}
    for p in all_imgs:
        rel = p.relative_to(STAGED).as_posix()
        sub = p.relative_to(img_root).parts[0].lower()
        try:
            with Image.open(p) as im:
                dims[rel] = (im.width, im.height)
                if sub in DELTA_DIRS and im.width * im.height >= 40000:
                    by_dir_dim[(sub, im.width, im.height)].append((rel, p))
        except Exception as e:
            print(f"  WARN: cannot open {rel}: {e}")

    # Detect exact aliases and AVFD / AVFP deltas
    delta_info = {}  # rel -> dict
    for (sub, w, h), grp in by_dir_dim.items():
        if len(grp) < 2:
            continue
        grp.sort(key=lambda x: x[0])
        bases = []  # (rel, rgba_int16)
        for rel, p in grp:
            arr = np.array(Image.open(p).convert("RGBA"), dtype=np.int16)
            best_idx = -1
            best_ratio = 1.0
            best_diff = None
            for idx, (brel, barr) in enumerate(bases[-8:]):
                real_idx = len(bases) - min(8, len(bases)) + idx
                diff = np.any(np.abs(arr - barr) > 3, axis=2)
                ratio = float(np.mean(diff))
                if ratio < best_ratio:
                    best_ratio = ratio
                    best_idx = real_idx
                    best_diff = diff
                    if ratio == 0.0:
                        break
            if best_idx >= 0 and best_ratio == 0.0:
                delta_info[rel] = {"kind": "alias", "base": bases[best_idx][0]}
            elif best_idx >= 0 and best_ratio < 0.45:
                brel, barr = bases[best_idx]
                ys, xs = np.where(best_diff)
                x0 = max(0, int(xs.min()) - 2)
                y0 = max(0, int(ys.min()) - 2)
                x1 = min(w, int(xs.max()) + 3)
                y1 = min(h, int(ys.max()) + 3)
                pw, ph = x1 - x0, y1 - y0
                bbox_ratio = (pw * ph) / (w * h)

                # Check if any pixel in bbox became more transparent than base
                sub_base = barr[y0:y1, x0:x1]
                sub_cur = arr[y0:y1, x0:x1]
                sub_diff = best_diff[y0:y1, x0:x1]
                alpha_dropped = bool(np.any((sub_cur[:, :, 3] < sub_base[:, :, 3] - 3) & sub_diff))

                if not alpha_dropped and best_ratio < bbox_ratio * 0.72:
                    # AVFD: alpha-masked overlay inside tight bbox (drawImage on top of base)
                    mask = dilate_mask(sub_diff, 2)
                    diff_rgba = np.zeros((ph, pw, 4), dtype=np.uint8)
                    diff_rgba[mask] = sub_cur[mask].astype(np.uint8)
                    diff_rgba[~mask, 3] = 0
                    diff_rgba = bleed_transparent(diff_rgba)
                    tid = "avfd_" + hashlib.sha256(f"{rel}|{brel}|{x0},{y0},{pw},{ph}".encode()).hexdigest()[:16]
                    patch_png = patch_dir / f"{tid}.png"
                    if not patch_png.is_file():
                        Image.fromarray(diff_rgba, "RGBA").save(patch_png, "PNG", compress_level=1)
                    delta_info[rel] = {
                        "kind": "avfd",
                        "base": brel,
                        "rect": [x0, y0, pw, ph],
                        "task_id": tid,
                        "patch_png": str(patch_png),
                    }
                elif bbox_ratio <= 0.65:
                    # AVFP: rectangular clearRect + drawImage patch
                    patch_rgba = sub_cur.astype(np.uint8)
                    tid = "avfp_" + hashlib.sha256(f"{rel}|{brel}|{x0},{y0},{pw},{ph}".encode()).hexdigest()[:16]
                    patch_png = patch_dir / f"{tid}.png"
                    if not patch_png.is_file():
                        Image.fromarray(patch_rgba, "RGBA").save(patch_png, "PNG", compress_level=1)
                    delta_info[rel] = {
                        "kind": "avfp",
                        "base": brel,
                        "rect": [x0, y0, pw, ph],
                        "task_id": tid,
                        "patch_png": str(patch_png),
                    }
                else:
                    bases.append((rel, arr))
            else:
                bases.append((rel, arr))

    avfd_c = sum(1 for v in delta_info.values() if v["kind"] == "avfd")
    avfp_c = sum(1 for v in delta_info.values() if v["kind"] == "avfp")
    alias_c = sum(1 for v in delta_info.values() if v["kind"] == "alias")
    print(f"[prep] Delta plan: {avfd_c} AVFD, {avfp_c} AVFP, {alias_c} exact aliases", flush=True)

    # Build manifest & encoding task list
    manifest = {}
    tasks: list[tuple[str, str, int, int, int]] = []
    seen_tid = set()

    for p in all_imgs:
        rel = p.relative_to(STAGED).as_posix()
        sub = p.relative_to(img_root).parts[0].lower()
        orig_sz = p.stat().st_size

        if rel in delta_info:
            di = delta_info[rel]
            if di["kind"] == "alias":
                manifest[rel] = {"kind": "alias", "base": di["base"], "orig_size": orig_sz}
                continue
            tid = di["task_id"]
            manifest[rel] = {
                "kind": di["kind"],
                "base": di["base"],
                "rect": di["rect"],
                "task_id": tid,
                "orig_size": orig_sz,
            }
            out_avif = avif_dir / f"{tid}.avif"
            if tid not in seen_tid and not (out_avif.is_file() and out_avif.stat().st_size > 0):
                seen_tid.add(tid)
                tasks.append((tid, di["patch_png"], 50, 85, speed))
        else:
            h = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
            q, aq = (60, 90) if sub in CRISP_DIRS else (45, 70)
            tid = f"img_{q}_{aq}_{h}"
            manifest[rel] = {"kind": "avif", "task_id": tid, "orig_size": orig_sz}
            out_avif = avif_dir / f"{tid}.avif"
            if tid not in seen_tid and not (out_avif.is_file() and out_avif.stat().st_size > 0):
                seen_tid.add(tid)
                src_path = str(p)
                # Ensure PNG input for avifenc compatibility (if jpg, convert once)
                if p.suffix.lower() != ".png":
                    conv_png = patch_dir / f"{tid}.png"
                    if not conv_png.is_file():
                        Image.open(p).convert("RGB").save(conv_png, "PNG", compress_level=1)
                    src_path = str(conv_png)
                tasks.append((tid, src_path, q, aq, speed))

    (CACHE / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8")
    return manifest, tasks


def _encode_local_one(args):
    tid, src_path, q, aq, spd, avif_dir_str = args
    out = Path(avif_dir_str) / f"{tid}.avif"
    if out.is_file() and out.stat().st_size > 0:
        return 1
    with Image.open(src_path) as im:
        if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
            rgba = im.convert("RGBA")
            out_im = rgba.convert("RGB") if rgba.getchannel("A").getextrema() == (255, 255) else rgba
        elif im.mode != "RGB":
            out_im = im.convert("RGB")
        else:
            out_im = im.copy()
        tmp = out.with_suffix(".tmp.avif")
        out_im.save(tmp, format="AVIF", quality=q, alpha_quality=aq, speed=spd)
        tmp.replace(out)
    return 1


def run_local(name, jobs, work_q, avif_dir, progress_cb):
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        while True:
            try:
                batch = work_q.get_nowait()
            except queue.Empty:
                break
            args = [(tid, src, q, aq, spd, str(avif_dir)) for tid, src, q, aq, spd in batch]
            list(pool.map(_encode_local_one, args))
            progress_cb(name, len(batch))
            work_q.task_done()


def run_ssh_worker(name, kind, host, jobs, py_or_bin, password, work_q, avif_dir, progress_cb):
    """kind: 'ssh-pil' | 'ssh-avifenc' | 'ssh-win-pil'"""
    is_win = kind == "ssh-win-pil"
    wid = name.replace(":", "_").replace("@", "_").replace(".", "_")
    remote_root = f"C:/tmp/rmmz_{wid}" if is_win else f"/tmp/rmmz_{wid}"

    ssh_base = (["sshpass", "-p", password] if password else []) + [
        "ssh", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=10", host
    ]
    ssh_sh = (f"sshpass -p '{password}' " if password else "") + f"ssh -o StrictHostKeyChecking=accept-new {host}"

    script = REMOTE_AVIFENC_PY if kind == "ssh-avifenc" else REMOTE_PIL_PY

    try:
        if is_win:
            py_bin = py_or_bin or r"C:\tmp\py313\python.exe"
            subprocess.run(
                ssh_base + [f'powershell -NoProfile -Command "New-Item -ItemType Directory -Force -Path \'{remote_root}\' | Out-Null"'],
                check=True,
            )
            subprocess.run(
                ssh_base + [f'{py_bin} -c "open(\'{remote_root}/enc.py\',\'w\').write(__import__(\'sys\').stdin.read())"'],
                input=script, text=True, check=True,
            )
        else:
            subprocess.run(
                ssh_base + [f"sh -c 'mkdir -p {remote_root} && cat > {remote_root}/enc.py'"],
                input=script, text=True, check=True,
            )

        while True:
            try:
                batch = work_q.get_nowait()
            except queue.Empty:
                break
            try:
                with tempfile.TemporaryDirectory() as td:
                    td_p = Path(td)
                    meta = []
                    for tid, src, q, aq, spd in batch:
                        shutil.copy2(src, td_p / f"{tid}.png")
                        meta.append([tid, q, aq, spd])
                    (td_p / "tasks.json").write_text(json.dumps(meta), "utf-8")

                    if is_win:
                        subprocess.run(
                            ssh_base + [f'powershell -NoProfile -Command "Remove-Item -Recurse -Force -ErrorAction SilentlyContinue \'{remote_root}/in\', \'{remote_root}/out\'; New-Item -ItemType Directory -Force -Path \'{remote_root}/in\', \'{remote_root}/out\' | Out-Null"'],
                            check=True,
                        )
                        subprocess.run(f'tar -cf - -C "{td_p}" . | {ssh_sh} "tar -xf - -C {remote_root}/in"', shell=True, check=True)
                        subprocess.run(ssh_base + [f"{py_bin} {remote_root}/enc.py {remote_root}/in {remote_root}/out {jobs}"], check=True)
                        subprocess.run(f'{ssh_sh} "tar -cf - -C {remote_root}/out ." | tar -xf - -C "{avif_dir}"', shell=True, check=True)
                    elif kind == "ssh-avifenc":
                        avifenc_bin = py_or_bin or "/opt/homebrew/bin/avifenc"
                        subprocess.run(ssh_base + [f"sh -c 'rm -rf {remote_root}/in {remote_root}/out && mkdir -p {remote_root}/in {remote_root}/out'"], check=True)
                        subprocess.run(f'tar -cf - -C "{td_p}" . | {ssh_sh} "sh -c \'tar -xf - -C {remote_root}/in\'"', shell=True, check=True)
                        subprocess.run(ssh_base + [f"sh -c '/opt/homebrew/bin/python3.12 {remote_root}/enc.py {remote_root}/in {remote_root}/out {jobs} {avifenc_bin}'"], check=True)
                        subprocess.run(f'{ssh_sh} "sh -c \'tar -cf - -C {remote_root}/out .\'" | tar -xf - -C "{avif_dir}"', shell=True, check=True)
                    else:
                        env_prefix = f"PYTHONPATH={py_or_bin} " if py_or_bin else ""
                        subprocess.run(ssh_base + [f"sh -c 'rm -rf {remote_root}/in {remote_root}/out && mkdir -p {remote_root}/in {remote_root}/out'"], check=True)
                        subprocess.run(f'tar -cf - -C "{td_p}" . | {ssh_sh} "sh -c \'tar -xf - -C {remote_root}/in\'"', shell=True, check=True)
                        subprocess.run(ssh_base + [f"sh -c '{env_prefix}python3 {remote_root}/enc.py {remote_root}/in {remote_root}/out {jobs}'"], check=True)
                        subprocess.run(f'{ssh_sh} "sh -c \'tar -cf - -C {remote_root}/out .\'" | tar -xf - -C "{avif_dir}"', shell=True, check=True)
                progress_cb(name, len(batch))
            except Exception as e:
                print(f"[{name}] batch failed ({e}), re-queuing {len(batch)} items!", flush=True)
                work_q.put(batch)
                break
            finally:
                work_q.task_done()
    except Exception as e:
        print(f"[{name}] worker init failed: {e}", flush=True)
    finally:
        if not is_win:
            subprocess.run(ssh_base + [f"sh -c 'rm -rf {remote_root}'"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def compress_audio(jobs: int = 10):
    audio_cache = CACHE / "audio"
    audio_cache.mkdir(parents=True, exist_ok=True)
    targets = []
    for sub in ("bgm", "bgs"):
        d = STAGED / "audio" / sub
        if not d.is_dir():
            continue
        for p in sorted(d.glob("*.ogg")):
            out = audio_cache / sub / p.name
            out.parent.mkdir(parents=True, exist_ok=True)
            if not (out.is_file() and out.stat().st_size > 0):
                targets.append((p, out))
    if not targets:
        print("[audio] All BGM/BGS already cached.", flush=True)
        return
    print(f"[audio] Compressing {len(targets)} BGM/BGS files to Ogg Vorbis -q:a 0 (jobs={jobs})...", flush=True)
    t0 = time.time()

    def enc_one(pair):
        src, dst = pair
        tmp = dst.with_suffix(".tmp.ogg")
        cmd = [
            "ffmpeg", "-y", "-v", "error", "-i", str(src),
            "-vn", "-c:a", "libvorbis", "-q:a", "0",
            "-map_metadata", "0", "-map_metadata:s:a", "0:s:a",
            str(tmp),
        ]
        r = subprocess.run(cmd)
        if r.returncode == 0 and tmp.is_file() and tmp.stat().st_size < src.stat().st_size:
            tmp.replace(dst)
        else:
            if tmp.exists():
                tmp.unlink()
            shutil.copy2(src, dst)
        return (src.stat().st_size, dst.stat().st_size)

    tot_in = tot_out = 0
    with ThreadPoolExecutor(max_workers=jobs) as ex:
        for sb, db in ex.map(enc_one, targets):
            tot_in += sb; tot_out += db
    print(
        f"[audio] Done in {time.time()-t0:.1f}s: {tot_in/1048576:.2f} MiB -> {tot_out/1048576:.2f} MiB "
        f"(-{(1 - tot_out/tot_in)*100:.1f}%)",
        flush=True,
    )


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--speed", type=int, default=0)
    ap.add_argument("--batch-size", type=int, default=12)
    ap.add_argument("--skip-audio", action="store_true")
    args = ap.parse_args()

    avif_dir = CACHE / f"avif_s{args.speed}"
    manifest, tasks = prepare_image_tasks(args.speed)
    print(f"[dist] Uncached AVIF tasks (speed={args.speed}): {len(tasks)}", flush=True)

    if tasks:
        # Sort largest files first so slow tasks don't straggle at the end!
        tasks.sort(key=lambda t: -Path(t[1]).stat().st_size)
        work_q: queue.Queue = queue.Queue()
        for i in range(0, len(tasks), args.batch_size):
            work_q.put(tasks[i : i + args.batch_size])

        lock = threading.Lock()
        done = 0
        t0 = time.time()

        def on_prog(wname, cnt):
            nonlocal done
            with lock:
                done += cnt
                dt = time.time() - t0
                rate = done / dt if dt > 0 else 0
                print(f"  [{wname}] +{cnt} -> {done}/{len(tasks)} ({rate:.2f} img/s, {dt:.0f}s)", flush=True)

        threads = [
            threading.Thread(target=run_local, args=("local:8", 8, work_q, avif_dir, on_prog)),
            threading.Thread(target=run_ssh_worker, args=("win1.3:14", "ssh-win-pil", "admin@192.168.1.3", 14, r"C:\tmp\py313\python.exe", "2328", work_q, avif_dir, on_prog)),
            threading.Thread(target=run_ssh_worker, args=("macmini1.116:10", "ssh-avifenc", "bemly@192.168.1.116", 10, "/opt/homebrew/bin/avifenc", "2328", work_q, avif_dir, on_prog)),
            threading.Thread(target=run_ssh_worker, args=("fnos:4", "ssh-pil", "fnos", 4, "/tmp/xq_py", None, work_q, avif_dir, on_prog)),
        ]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        print(f"[dist] AVIF encoding finished in {time.time()-t0:.1f}s!", flush=True)

    if not args.skip_audio:
        compress_audio(jobs=10)

    # Print summary
    tot_orig = tot_comp = 0
    for rel, info in manifest.items():
        tot_orig += info["orig_size"]
        if info["kind"] == "alias":
            continue
        c = avif_dir / f"{info['task_id']}.avif"
        if c.is_file():
            tot_comp += min(c.stat().st_size, info["orig_size"])
        else:
            tot_comp += info["orig_size"]
    print(f"\n=== IMAGE SUMMARY: {tot_orig/1048576:.2f} MiB -> {tot_comp/1048576:.2f} MiB (-{(1-tot_comp/tot_orig)*100:.1f}%) ===")


if __name__ == "__main__":
    main()
