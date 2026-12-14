#!/usr/bin/env python3
"""Stage an unpacked, ready-to-run BLACK SOULS 1/2 directory for WASM prototypes.

Usage:
  python3 tools/bs_stage_web.py --raw games/bs1 --archive games/bs1-archive --out games/bs1-staged

Rules:
- Copies loose runtime assets from --raw (excluding Game.rgss3a, Game.exe, System/, omake/,
  Steam metadata, saves, and fonts/).
- Overlays all decrypted files from --archive on top (matching Windows Game.exe precedence
  where archive entries override loose files).
- Flattens all *.ttf / *.otf from raw fonts/ (and archive fonts/ if any) into top-level Fonts/.
- Normalizes all relative paths to Unicode NFC.
- Optionally creates Data/MapInfos.rvdata copy if --copy-mapinfos-rvdata is passed (needed
  when scripts reference legacy .rvdata name).
"""
import argparse
import filecmp
import json
import shutil
import unicodedata
from pathlib import Path

SKIP_DIRS = {"system", "omake", "fonts", "おまけ"}
SKIP_ROOT_FILES = {
    "game.rgss3a",
    "game.exe",
    "steam_api.dll",
    "steam_autocloud.vdf",
    "installscript.vdf",
    "installscript2.vdf",
    "ver.txt",
    "read_me.txt",
    "地図.png",
    "攻略.txt",
    "攻略提示.txt",
    "注意！！！.txt",
    "注意!!.txt",
}
SKIP_EXTS = {".txt", ".doc", ".url"}
FONT_EXTS = {".ttf", ".otf", ".ttc"}


def is_save(name: str) -> bool:
    low = name.lower()
    return low.startswith("save") and low.endswith(".rvdata2")


def nfc_rel(rel: Path) -> Path:
    return Path(*(unicodedata.normalize("NFC", part) for part in rel.parts))


def copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)


def stage(raw_dir: Path, archive_dir: Path, out_dir: Path, copy_mapinfos: bool) -> dict:
    raw_dir = raw_dir.resolve()
    archive_dir = archive_dir.resolve()
    out_dir = out_dir.resolve()
    if out_dir == raw_dir or out_dir == archive_dir:
        raise SystemExit("out_dir must differ from raw_dir and archive_dir")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)

    loose_copied = 0
    for src in sorted(raw_dir.rglob("*")):
        if not src.is_file():
            continue
        rel = nfc_rel(src.relative_to(raw_dir))
        if rel.parts[0].lower() in SKIP_DIRS:
            continue
        if len(rel.parts) == 1 and (rel.name.lower() in SKIP_ROOT_FILES or is_save(rel.name)):
            continue
        copy_file(src, out_dir / rel)
        loose_copied += 1

    arch_same = 0
    arch_diff = 0
    arch_new = 0
    diff_list = []
    for src in sorted(archive_dir.rglob("*")):
        if not src.is_file():
            continue
        rel = nfc_rel(src.relative_to(archive_dir))
        if rel.parts[0].lower() == "fonts":
            continue
        dst = out_dir / rel
        if dst.exists():
            if filecmp.cmp(src, dst, shallow=False):
                arch_same += 1
                continue
            arch_diff += 1
            diff_list.append(str(rel))
        else:
            arch_new += 1
        copy_file(src, dst)

    # Flatten fonts into top-level Fonts/
    fonts_copied = []
    for base in (raw_dir, archive_dir):
        for child in base.iterdir():
            if child.is_dir() and child.name.lower() == "fonts":
                for f in sorted(child.rglob("*")):
                    if f.is_file() and f.suffix.lower() in FONT_EXTS:
                        dst = out_dir / "Fonts" / unicodedata.normalize("NFC", f.name)
                        copy_file(f, dst)
                        if f.name not in fonts_copied:
                            fonts_copied.append(f.name)

    if copy_mapinfos:
        mi = out_dir / "Data" / "MapInfos.rvdata2"
        if mi.is_file():
            shutil.copy2(mi, mi.with_suffix(".rvdata"))

    all_files = [p for p in out_dir.rglob("*") if p.is_file()]
    total_bytes = sum(p.stat().st_size for p in all_files)
    summary = {
        "raw": str(raw_dir),
        "archive": str(archive_dir),
        "out": str(out_dir),
        "loose_copied": loose_copied,
        "archive_same_as_loose": arch_same,
        "archive_overrides_loose": arch_diff,
        "archive_new": arch_new,
        "override_samples": diff_list[:30],
        "fonts": fonts_copied,
        "total_files": len(all_files),
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / (1024 * 1024), 2),
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return summary


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--raw", required=True, type=Path)
    ap.add_argument("--archive", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--copy-mapinfos-rvdata", action="store_true")
    args = ap.parse_args()
    stage(args.raw, args.archive, args.out, args.copy_mapinfos_rvdata)


if __name__ == "__main__":
    main()
