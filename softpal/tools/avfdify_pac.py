#!/usr/bin/env python3
"""AVFD 全量编码：把差分链替换为 base-AVIF + AVFD(带 alpha 的覆盖层 AVIF)。

输入：avfd-export 产出的 `<root>/_avfd_work/index.tsv` 与 `raw/*.raw`。
策略：
- 链级 min 判定：新链（base AVIF + Σ diff AVFD）总大小 < 原链总大小才整链替换
- 编码统一 q60 / alpha q80 / speed=4（与图片管线同档）
- diff 层 alpha = 膨胀(变化掩码, 2px) ∩ patch 区域；RGB = 还原图像素；
  alpha==0 处 RGB 预乘清零
- 逐条落盘缓存（`raw/*.avif` / `raw/*.baseavif`），中断可续
- 重写 pac：base 条目 -> AVIF 字节；diff 条目 -> AVFD 容器
"""

import argparse
import csv
import io
import os
import struct
import time

import numpy as np
from PIL import Image

HEADER = 0x804
ENTRY = 40


def load_raw(path):
    buf = open(path, "rb").read()
    assert buf[:4] == b"RAW1"
    w, h = struct.unpack_from("<II", buf, 4)
    return w, h, buf[12:]


def np_from(buf, w, h):
    return np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4).astype(np.int16)


def premul_zero(a):
    a = a.copy()
    z = a[:, :, 3] == 0
    a[z, 0:3] = 0
    return a


def encode_avif(arr):
    b = io.BytesIO()
    Image.fromarray(arr.astype("uint8"), "RGBA").save(
        b, "AVIF", quality=70, alpha_quality=100, speed=4
    )
    return b.getvalue()


def bleed_transparent(rgba):
    """把 alpha<128 的像素 RGB 改成最近不透明像素的颜色。

    AVIF 有损编码会把透明区的 RGB 压成 0（黑），线性采样和压缩扩散时这层黑会
    渗到有效像素的边缘，形成 1-2px 黑框。先把透明区染成邻近内容色，压缩就不会带黑。
    """
    op = rgba[:, :, 3] >= 128
    if not op.any():
        return rgba
    try:
        from scipy import ndimage  # noqa: PLC0415
    except ImportError:  # scipy 缺失时退化为 3 轮膨胀扩散
        out = rgba.copy()
        for _ in range(3):
            for dy, dx in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                shifted = np.roll(np.roll(out, dy, axis=0), dx, axis=1)
                src_op = shifted[:, :, 3] >= 128
                take = (~(out[:, :, 3] >= 128)) & src_op
                out[take, :3] = shifted[take, :3]
        return out
    idx = ndimage.distance_transform_edt(~op, return_distances=False, return_indices=True)
    out = rgba.copy()
    out[:, :, :3] = rgba[tuple(idx)][:, :, :3]
    return out


def dilate(m, it=2):
    for _ in range(it):
        m2 = m.copy()
        m2[1:, :] |= m[:-1, :]
        m2[:-1, :] |= m[1:, :]
        m2[:, 1:] |= m[:, :-1]
        m2[:, :-1] |= m[:, 1:]
        m = m2
    return m


def avfd_container(base_name, avif_bytes):
    nb = base_name.encode("latin1")
    return b"AVFD" + struct.pack("<I", len(nb)) + nb + avif_bytes


def read_pac(path):
    data = open(path, "rb").read()
    assert data[:4] == b"PAC ", path
    n = struct.unpack_from("<I", data, 8)[0]
    entries = []
    for i in range(n):
        o = HEADER + ENTRY * i
        name = data[o : o + 32].split(b"\0")[0].decode("cp932", "replace")
        size, off = struct.unpack_from("<II", data, o + 32)
        entries.append([name, size, data[off : off + size]])
    return entries


def write_pac(path, entries):
    n = len(entries)
    header = bytearray(open(path, "rb").read()[:HEADER])
    cursor = HEADER + ENTRY * n
    index = bytearray()
    body = bytearray()
    for name, _size, blob in entries:
        index += name.encode("cp932")[:32].ljust(32, b"\0")
        index += struct.pack("<II", len(blob), cursor)
        body += blob
        cursor += len(blob)
    struct.pack_into("<I", header, 8, n)
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(bytes(header) + bytes(index) + bytes(body))
    os.replace(tmp, path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--work", default="_avfd_work")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    import concurrent.futures

    work = os.path.join(args.root, args.work)
    raw_dir = os.path.join(work, "raw")
    rows = list(csv.DictReader(open(os.path.join(work, "index.tsv")), delimiter="\t"))
    bases = [r for r in rows if r["kind"] == "BASE"]
    diffs = [r for r in rows if r["kind"] == "DIFF"]
    by_base = {}
    for r in diffs:
        by_base.setdefault(r["base"].lower(), []).append(r)
    print(f"chains: {len(bases)} base, {len(diffs)} diffs")

    # ---- 按链编码：base_av 一次性解码，链内 diff 逐个编码后即弃 ----
    def enc_chain(args_tuple):
        r, ds = args_tuple
        bname = r["name"].lower()
        cache_b = os.path.join(raw_dir, f"{r['pac']}__{r['name']}.baseavif")
        if os.path.exists(cache_b):
            blob_b = open(cache_b, "rb").read()
        else:
            try:
                w, h, buf = load_raw(os.path.join(raw_dir, f"{r['pac']}__{r['name']}.raw"))
                blob_b = encode_avif(
                    bleed_transparent(premul_zero(np_from(buf, w, h)).astype(np.uint8))
                )
            except Exception as e:  # noqa: BLE001
                return r, ds, None, {}, str(e)
            with open(cache_b, "wb") as fh:
                fh.write(blob_b)
        # 解码 base AVIF（uint8 即可，比较用 int16 视图）
        im = Image.open(io.BytesIO(blob_b))
        im.load()
        base_av8 = np.frombuffer(im.convert("RGBA").tobytes(), dtype=np.uint8).reshape(
            im.size[1], im.size[0], 4
        )
        out = {}
        err = None
        for d in ds:
            dn = d["name"].lower()
            cache_d = os.path.join(raw_dir, f"{d['pac']}__{d['name']}.avif")
            if os.path.exists(cache_d):
                out[dn] = open(cache_d, "rb").read()
                continue
            try:
                pw, ph, ox, oy = [int(x) for x in d["patch"].replace("x", ",").replace("@", ",").split(",")]
                w, h, buf = load_raw(os.path.join(raw_dir, f"{d['pac']}__{d['name']}.raw"))
                d_raw = np.frombuffer(buf, dtype=np.uint8).reshape(h, w, 4)
                base_av = base_av8.astype(np.int16)
                true = base_av.copy()
                m0 = d_raw[:, :, 3] == 255
                true[m0] = d_raw[m0].astype(np.int16)
                zone = np.zeros(true.shape[:2], bool)
                zone[oy : oy + ph, ox : ox + pw] = True
                changed = zone & (np.abs(true - base_av).max(axis=2) > 0)
                m = dilate(changed, 2) & zone
                a2 = d_raw.copy()
                # 膨胀出来的那圈本意只是「多覆盖一点」防压缩漏边，颜色必须沿用原图，
                # 否则这里取到的是 d_raw 透明区的黑像素 —— 那 2px 黑环就是五官黑框的来源。
                fill = m & ~changed
                a2[fill, 0:3] = true[fill, 0:3].astype(np.uint8)
                a2[:, :, 3] = np.where(m, 255, 0)
                a2 = premul_zero(a2.astype(np.int16))
                blob = encode_avif(bleed_transparent(a2.astype(np.uint8)))
            except Exception as e:  # noqa: BLE001
                err = f"{d['name']}: {e}"
                break
            with open(cache_d, "wb") as fh:
                fh.write(blob)
            out[dn] = blob
        return r, ds, blob_b, out, err

    t0 = time.time()
    chains_ok = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.jobs) as ex:
        futs = [ex.submit(enc_chain, (r, by_base.get(r["name"].lower(), []))) for r in bases]
        results = []
        for fut in concurrent.futures.as_completed(futs):
            r, ds, blob_b, dmap, err = fut.result()
            chains_ok += 1
            if chains_ok % 10 == 0:
                print(f"  chain {chains_ok}/{len(bases)}  {time.time()-t0:.0f}s")
            if err:
                print(f"  chain {r['name']} encode fail: {err}")
                continue
            results.append((r, ds, blob_b, dmap))
    print(f"chains encoded: {chains_ok}/{len(bases)}  {time.time()-t0:.0f}s")

    # ---- 链级 min 判定 ----
    replace = {}  # (pac, lower_name) -> bytes
    saved = 0
    skipped = 0
    for r, ds, blob_b, dmap in results:
        if blob_b is None or any(d["name"].lower() not in dmap for d in ds):
            skipped += 1
            continue
        old_total = int(r["entry_size"]) + sum(int(d["entry_size"]) for d in ds)
        new_total = len(blob_b) + sum(len(dmap[d["name"].lower()]) for d in ds)
        if new_total < old_total:
            saved += old_total - new_total
            replace[(r["pac"], r["name"].lower())] = blob_b
            for d in ds:
                dn = d["name"].lower()
                replace[(d["pac"], dn)] = avfd_container(r["name"], dmap[dn])
        else:
            skipped += 1
    print(f"chains replaced: {len(replace)} entries, saved {saved/1e6:.1f} MB, skipped chains: {skipped}")

    if args.dry_run:
        return

    # ---- 重建 pac（按 pac 分组重写；条目顺序与名字不变）----
    by_pac = {}
    for (pac, name), blob in replace.items():
        by_pac.setdefault(pac, {})[name] = blob
    backup_dir = os.path.join(args.root, "_windows_only", "orig_pac")
    os.makedirs(backup_dir, exist_ok=True)
    for pac, repl in sorted(by_pac.items()):
        path = os.path.join(args.root, f"{pac}.pac")
        # 本轮前版本备份（可回退到 AVFD 化之前的状态）
        pre = os.path.join(backup_dir, f"{pac}.pac.pre-avfd")
        if not os.path.exists(pre):
            import shutil

            shutil.copy2(path, pre)
        entries = read_pac(path)
        n_changed = 0
        for e in entries:
            key = e[0].lower()
            if key in repl:
                e[2] = repl[key]
                e[1] = len(e[2])
                n_changed += 1
        write_pac(path, entries)
        print(f"  {pac}.pac: {n_changed} entries replaced, size now {os.path.getsize(path)/1e6:.1f} MB")


if __name__ == "__main__":
    main()
