#!/usr/bin/env python3
"""Conservative static reference audit for Nyaruru staged/ assets.
Moves confirmed unreferenced assets to unused-assets/ (preserving relative paths).
"""
from __future__ import annotations

import argparse
import re
import shutil
import zipfile
from collections import Counter
from pathlib import Path

ROOT = Path("/Users/bemly/Projects/webgame/RMMZ/nyaruru")
STAGED = ROOT / "staged"
UNUSED = ROOT / "unused-assets"


def build_corpus() -> tuple[str, set[str]]:
    """Build a giant lowercase text corpus from all code, data, TMX/TSX, XLSX, Live2D JSON, and Effekseer files."""
    chunks: list[str] = []

    # 1. JS, JSON, TMX, TSX, CSS, HTML
    for ext in ("*.js", "*.json", "*.tmx", "*.tsx", "*.css", "*.html"):
        for p in STAGED.rglob(ext):
            if "libs" in p.parts:
                continue
            try:
                chunks.append(p.read_text(encoding="utf-8", errors="ignore"))
            except Exception:
                pass

    # 2. XLSX (all XML inside the zip)
    for p in STAGED.rglob("*.xlsx"):
        try:
            with zipfile.ZipFile(p) as zf:
                for name in zf.namelist():
                    if name.endswith(".xml"):
                        chunks.append(zf.read(name).decode("utf-8", errors="ignore"))
        except Exception:
            pass

    # 3. Effekseer .efkefc / .efkmat / .efkmatd (contains UTF-16LE and ASCII texture paths)
    for ext in ("*.efkefc", "*.efkmat", "*.efkmatd"):
        for p in STAGED.rglob(ext):
            b = p.read_bytes()
            chunks.append(b.decode("utf-16le", errors="ignore"))
            chunks.append(b.decode("latin1", errors="ignore"))

    full = "\n".join(chunks).lower()
    # Extract all identifier-like tokens for fast O(1) stem lookup
    tokens = set(re.findall(r"[a-z0-9_;@#.\-+/]+", full))
    return full, tokens


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="Actually move unused files to unused-assets/")
    args = ap.parse_args()

    print("[audit] Building reference corpus from js/, data/, effects/, live2d/ ...", flush=True)
    corpus, tokens = build_corpus()
    print(f"[audit] Corpus size: {len(corpus)/1048576:.2f} MiB, unique tokens: {len(tokens)}", flush=True)

    # Known safe/always-keep directories or patterns (dynamic naming by frame/number/character)
    # Check candidate asset files in img/, audio/, effects/
    candidates: list[Path] = []
    for sub in ("img", "audio", "effects"):
        d = STAGED / sub
        if d.is_dir():
            for p in sorted(d.rglob("*")):
                if p.is_file() and p.suffix.lower() in (".png", ".ogg", ".efkefc", ".efkmodel", ".efkmat", ".efkmatd"):
                    candidates.append(p)

    # Also check img/artwork/ dynamic naming: character folder + expression stem
    unused_files: list[Path] = []
    by_dir: Counter[str] = Counter()
    sz_by_dir: Counter[str] = Counter()

    for p in candidates:
        rel = p.relative_to(STAGED).as_posix()
        rel_l = rel.lower()
        stem_l = p.stem.lower()
        name_l = p.name.lower()

        # Always keep boot/system/live2d/achievement/ui/characters/tilesets/artwork/overlays if referenced by stem OR dynamic pattern
        # 1. Exact stem or filename in corpus
        if stem_l in tokens or name_l in tokens:
            continue
        # 2. Substring match for stems >= 4 chars (catches concatenated prefixes/suffixes)
        if len(stem_l) >= 4 and stem_l in corpus:
            continue
        # 3. Special dynamic patterns in Nyaruru:
        #    - img/characters/ files often start with ';', '!', '$' or end with digits (animation frames)
        clean_stem = stem_l.lstrip(";!$%")
        if len(clean_stem) >= 4 and clean_stem in corpus:
            continue
        #    - numbered animation frames like foo1, foo2, foo_01, foo_1
        base_no_num = re.sub(r"[_-]?\d+$", "", clean_stem)
        if len(base_no_num) >= 4 and base_no_num in corpus:
            continue
        #    - live2d textures are referenced inside .model3.json (already in corpus)
        #    - achievement icons dynamically append 'A' for unlocked state
        if rel_l.startswith("img/live2d/") or rel_l.startswith("img/achievement/"):
            continue
        #    - img/artwork/ has <Char>/<expr>.png where code builds `img/artwork/${char}/${expr}`
        if rel_l.startswith("img/artwork/"):
            parts = p.relative_to(STAGED / "img/artwork").parts
            if len(parts) == 2:
                char_l = parts[0].lower()
                expr_l = p.stem.lower()
                if char_l in corpus and (expr_l in corpus or expr_l.replace("_legal", "") in corpus):
                    # Keep non-legal; _legal is unused when NYA.LEGAL=false!
                    if not expr_l.endswith("_legal"):
                        continue

        unused_files.append(p)
        top = "/".join(p.relative_to(STAGED).parts[:2])
        by_dir[top] += 1
        sz_by_dir[top] += p.stat().st_size

    tot_sz = sum(p.stat().st_size for p in unused_files)
    print(f"\n[audit] Candidate unreferenced files: {len(unused_files)} / {len(candidates)} ({tot_sz/1048576:.2f} MiB)")
    for k, sz in sz_by_dir.most_common():
        print(f"  {k:26s} {by_dir[k]:4d} files  {sz/1048576:7.2f} MiB")

    print("\nSample unused files (largest 30):")
    for p in sorted(unused_files, key=lambda x: -x.stat().st_size)[:30]:
        print(f"  {p.stat().st_size/1024:8.1f} KB  {p.relative_to(STAGED).as_posix()}")

    if args.apply and unused_files:
        UNUSED.mkdir(parents=True, exist_ok=True)
        for p in unused_files:
            rel = p.relative_to(STAGED)
            dst = UNUSED / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(p), str(dst))
        print(f"\n[audit] Moved {len(unused_files)} files ({tot_sz/1048576:.2f} MiB) to {UNUSED}")


if __name__ == "__main__":
    main()
