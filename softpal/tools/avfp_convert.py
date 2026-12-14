#!/usr/bin/env python3
"""把 AVFD（整画布 alpha 蒙版）差分改写成 AVFP（矩形覆盖补丁）。

背景
----
原版 PGD3 差分是「矩形补丁」：矩形内像素连同 alpha 整体覆盖到 base 上，
矩形外一个字节都不动。上一轮移植把它改写成了「整画布 + alpha 蒙版」，
蒙版内只保留变化像素、并向外膨胀 2px 防压缩漏边；膨胀那一圈 RGB 取自
源 raw 的透明黑，于是 alpha=255 而 RGB=0，合成后就是五官外侧的 2px 黑框。

本工具改回原版语义：差分条目只存「原版 patch 矩形」那一块 AVIF，
引擎把它整块盖回 base。没有蒙版边界，就没有黑框可产生。

数据来源
--------
- 像素来源：第一代归档（PGD3 原件）经 `avfd-export` 导出的 raw，
  是单次有损之前的精确值；不用现用 AVFD 二次解码，避免多一代损失。
- 底图：保持现用 pac 里的 AVIF 条目原样不动（不重新编码，体积与画质都不变）。

AVFP 容器
---------
`AVFP` + u32 名长度 + base 名 + u32 x + u32 y + u32 w + u32 h + AVIF(w×h)

用法
----
  python3 tools/avfp_convert.py --work /tmp/gen1all/_avfd_work \\
      --game "<游戏目录>" --out /tmp/stage --pac face,st,ev --jobs 8
"""

from __future__ import annotations

import argparse
import csv
import io
import os
import struct
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np
from PIL import Image

HEADER = 0x804
ENTRY = 40
MAGIC_DIFF_OLD = b"AVFD"
MAGIC_DIFF_NEW = b"AVFP"


# ---------------------------------------------------------------- pac 读写


def read_pac(path: str) -> tuple[bytes, list[tuple[str, bytes]]]:
    data = open(path, "rb").read()
    if data[:4] != b"PAC ":
        raise SystemExit(f"{path} 不是 pac")
    n = struct.unpack_from("<I", data, 8)[0]
    out = []
    for i in range(n):
        o = HEADER + ENTRY * i
        name = data[o : o + 32].split(b"\0")[0].decode("cp932", "replace")
        size, off = struct.unpack_from("<II", data, o + 32)
        out.append((name, data[off : off + size]))
    return data[:HEADER], out


def write_pac(path: str, header: bytes, entries: list[tuple[str, bytes]]) -> None:
    hdr = bytearray(header)
    struct.pack_into("<I", hdr, 8, len(entries))
    cursor = HEADER + ENTRY * len(entries)
    index = bytearray()
    body = bytearray()
    for name, blob in entries:
        index += name.encode("cp932")[:32].ljust(32, b"\0")
        index += struct.pack("<II", len(blob), cursor)
        body += blob
        cursor += len(blob)
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(bytes(hdr) + bytes(index) + bytes(body))
    os.replace(tmp, path)


# ---------------------------------------------------------------- raw 读写


def load_raw(path: str) -> np.ndarray:
    with open(path, "rb") as fh:
        b = fh.read()
    if b[:4] != b"RAW1":
        raise SystemExit(f"{path} 不是 RAW1")
    w, h = struct.unpack_from("<II", b, 4)
    return np.frombuffer(b[12:], dtype=np.uint8).reshape(h, w, 4)


def inner_avif(blob: bytes) -> bytes:
    if blob.startswith(MAGIC_DIFF_OLD):
        return blob[8 + struct.unpack_from("<I", blob, 4)[0] :]
    return blob


# ---------------------------------------------------------------- 编码


def bleed_transparent(rgba: np.ndarray) -> np.ndarray:
    """把 alpha=0 的 RGB 换成最近不透明像素色。

    AVIF 有损编码会把透明区的 RGB 压成 0；线性采样时这层黑会渗进有效像素
    边缘，形成 1-2px 黑边。先在编码前把透明区染成邻近内容色即可消除。
    """
    opaque = rgba[:, :, 3] > 0
    if not opaque.any() or opaque.all():
        return rgba
    from scipy import ndimage

    idx = ndimage.distance_transform_edt(
        ~opaque, return_distances=False, return_indices=True
    )
    out = rgba.copy()
    out[:, :, :3] = rgba[tuple(idx)][:, :, :3]
    return out


def encode_avif(rgba: np.ndarray, quality: int, alpha_quality: int) -> bytes:
    buf = io.BytesIO()
    Image.fromarray(rgba, "RGBA").save(
        buf, "AVIF", quality=quality, alpha_quality=alpha_quality, speed=4
    )
    return buf.getvalue()


def build_avfp(base_name: str, rect: tuple[int, int, int, int], avif: bytes) -> bytes:
    nb = base_name.encode("latin1")
    x, y, w, h = rect
    return (
        MAGIC_DIFF_NEW
        + struct.pack("<I", len(nb))
        + nb
        + struct.pack("<IIII", x, y, w, h)
        + avif
    )


def dilate(mask: np.ndarray, it: int = 2) -> np.ndarray:
    for _ in range(it):
        m = mask.copy()
        m[1:, :] |= mask[:-1, :]
        m[:-1, :] |= mask[1:, :]
        m[:, 1:] |= mask[:, :-1]
        m[:, :-1] |= mask[:, 1:]
        mask = m
    return mask


def clean_avfd(base_img: np.ndarray, target: np.ndarray, changed: np.ndarray,
               rect: tuple[int, int, int, int], quality: int, alpha_quality: int) -> bytes:
    """生成「没有黑环」的 AVFD 整画布蒙版层。

    与旧的转换代码的唯一区别：膨胀出来的那 2px 环，颜色取目标图（= base 在该处
    的值），而不是源 raw 透明区的 0。环本来就没有变化，用真实颜色覆盖在视觉上
    等价于 base，但不会画出一圈不透明纯黑。

    透明区只在紧贴蒙版 2px 范围内做颜色扩散，其余保持 (0,0,0,0)，以维持压缩率。
    """
    h, w = base_img.shape[:2]
    x, y, pw, ph = rect
    zone = np.zeros((h, w), bool)
    zone[y : y + ph, x : x + pw] = True
    mask = dilate(changed, 2) & zone
    ring = mask & ~changed

    canvas = np.zeros((h, w, 4), np.uint8)
    canvas[changed] = target[changed]
    canvas[ring] = target[ring]
    canvas[mask, 3] = 255

    opaque = canvas[:, :, 3] > 0
    if not opaque.all():
        try:
            from scipy import ndimage

            dist, idx = ndimage.distance_transform_edt(
                ~opaque, return_distances=True, return_indices=True
            )
            near = (~opaque) & (dist <= 2.0)
            canvas[near, :3] = canvas[tuple(idx)][near, :3]
        except ImportError:
            pass
    return encode_avif(canvas, quality, alpha_quality)


def build_avfd(base_name: str, avif: bytes) -> bytes:
    nb = base_name.encode("latin1")
    return MAGIC_DIFF_OLD + struct.pack("<I", len(nb)) + nb + avif


# ---------------------------------------------------------------- 转换主体


def convert_chain(args) -> tuple[str, list[tuple[str, bytes, tuple[int, int, int, int], str]], list[str]]:
    """处理一条链：同一个 base 下的所有目标差分。

    每条同时生成两种「无黑环」候选，取字节更小者：
    - AVFP 矩形补丁：差分面积占矩形比例高时更省（face/st 多数走这条）
    - 干净 AVFD 整画布蒙版：变化极稀疏、画布又大时更省（ev 部分条目走这条）
    """
    pac, base, items, work, quality, alpha_quality = args
    raw_dir = os.path.join(work, "raw")
    base_img = load_raw(os.path.join(raw_dir, f"{pac}__{base}.raw"))
    bh, bw = base_img.shape[:2]
    out = []
    errs = []
    for name, rect in items:
        try:
            diff = load_raw(os.path.join(raw_dir, f"{pac}__{name}.raw"))
            if diff.shape[:2] != (bh, bw):
                errs.append(f"{name}: 差分尺寸 {diff.shape[:2]} 与 base {(bh, bw)} 不符")
                continue
            x, y, w, h = rect
            if x < 0 or y < 0 or w <= 0 or h <= 0 or x + w > bw or y + h > bh:
                errs.append(f"{name}: 矩形 {rect} 超出 {bw}x{bh}")
                continue
            target = base_img.copy()
            changed = diff[:, :, 3] == 255
            target[changed] = diff[changed]

            patch = target[y : y + h, x : x + w].copy()
            fp = build_avfp(
                base, rect, encode_avif(bleed_transparent(patch), quality, alpha_quality)
            )
            canvas = clean_avfd(base_img, target, changed, rect, quality, alpha_quality)
            fd = build_avfd(base, canvas)

            if len(fp) <= len(fd):
                out.append((name, fp, rect, "fp"))
            else:
                out.append((name, fd, rect, "fd"))
        except Exception as exc:  # noqa: BLE001
            errs.append(f"{name}: {exc}")
    return base, out, errs


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--work", required=True, help="avfd-export 的 _avfd_work 目录")
    ap.add_argument("--game", required=True, help="现用游戏目录（读底图与现有 pac）")
    ap.add_argument("--out", required=True, help="输出目录（不覆盖线上）")
    ap.add_argument("--pac", default="face,st,ev")
    ap.add_argument("--jobs", type=int, default=8)
    ap.add_argument("--quality", type=int, default=55)
    ap.add_argument("--alpha-quality", type=int, default=80)
    args = ap.parse_args()

    rows = list(csv.DictReader(open(os.path.join(args.work, "index.tsv")), delimiter="\t"))
    role = {(r["pac"], r["name"].lower()): r["kind"] for r in rows}
    baseof = {
        (r["pac"], r["name"].lower()): r["base"].lower()
        for r in rows
        if r["kind"] == "DIFF"
    }
    # patch 几何：w×h@x,y
    geom = {}
    for r in rows:
        if r["kind"] != "DIFF":
            continue
        if not r.get("patch"):
            continue  # 无矩形信息的差分（如中断导出的残行）不参与 AVFP 改写
        wh, xy = r["patch"].split("@")
        w, h = (int(v) for v in wh.split("x"))
        x, y = (int(v) for v in xy.split(","))
        geom[(r["pac"], r["name"].lower())] = (x, y, w, h)

    os.makedirs(args.out, exist_ok=True)
    summary = []
    for pac in [p.strip() for p in args.pac.split(",") if p.strip()]:
        src = os.path.join(args.game, f"{pac}.pac")
        header, entries = read_pac(src)
        groups: dict[str, list[tuple[str, tuple[int, int, int, int]]]] = {}
        skipped_role = 0
        for name, blob in entries:
            ln = name.lower()
            # 差分条目判定只看 raws 索引：允许重编任何旧格式（AVFD/AVFP/PGD3），
            # 便于用 PGD3 原件真值 raws 重做上一代被污染的差分（黑环固化）。
            if (pac, ln) not in geom:
                skipped_role += 1
                continue
            base = baseof[(pac, ln)]
            if role.get((pac, base)) != "BASE":
                skipped_role += 1
                continue
            groups.setdefault(base, []).append((ln, geom[(pac, ln)]))

        tasks = [
            (pac, b, items, args.work, args.quality, args.alpha_quality)
            for b, items in sorted(groups.items())
        ]
        produced: dict[str, tuple[bytes, tuple[int, int, int, int]]] = {}
        kinds: dict[str, int] = {}
        errors: list[str] = []
        with ProcessPoolExecutor(max_workers=args.jobs) as pool:
            for base, outs, errs in pool.map(convert_chain, tasks):
                errors.extend(errs)
                for name, blob, rect, kind in outs:
                    produced[name] = (blob, rect)
                    kinds[kind] = kinds.get(kind, 0) + 1

        before = after = 0
        new_entries = []
        replaced = 0
        for name, blob in entries:
            ln = name.lower()
            if ln in produced:
                nb, _rect = produced[ln]
                before += len(blob)
                after += len(nb)
                replaced += 1
                new_entries.append((name, nb))
            else:
                new_entries.append((name, blob))

        dst = os.path.join(args.out, f"{pac}.pac")
        write_pac(dst, header, new_entries)
        old_size = os.path.getsize(src)
        new_size = os.path.getsize(dst)
        summary.append(
            (pac, replaced, before, after, skipped_role, old_size, new_size, len(errors), dict(kinds))
        )
        for e in errors[:5]:
            print(f"  [错误] {pac} {e}", file=sys.stderr)

    print(
        f"{'pac':6s} {'替换':>6s} {'差分前B':>12s} {'差分后B':>12s} "
        f"{'补丁/蒙版':>9s} {'pac前MB':>9s} {'pac后MB':>9s} {'错':>3s}"
    )
    for pac, n, b, a, sk, os_, ns, err, kk in summary:
        fmt = f"{kk.get('fp',0)}/{kk.get('fd',0)}"
        print(
            f"{pac:6s} {n:>6d} {b:>12,} {a:>12,} {fmt:>9s} "
            f"{os_/1048576:>9.2f} {ns/1048576:>9.2f} {err:>3d}"
        )
    tot_b = sum(s[2] for s in summary)
    tot_a = sum(s[3] for s in summary)
    print(f"差分合计 {tot_b:,} → {tot_a:,} B  ({tot_a/tot_b*100:.0f}%，省 {(tot_b-tot_a)/1048576:.2f} MB)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
