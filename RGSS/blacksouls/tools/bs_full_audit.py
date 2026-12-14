#!/usr/bin/env python3
"""Comprehensive asset, compression, language, font, and script compatibility audit
for BLACK SOULS 1 & 2.

Usage:
  python3 tools/bs_full_audit.py /Users/bemly/Projects/webgame/blacksouls/games > /tmp/audit.json
"""
import collections
import gzip
import hashlib
import json
import os
import re
import struct
import sys
import unicodedata
import zlib
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rm_marshal  # noqa: E402


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def walk_files(root: Path):
    return [p for p in sorted(root.rglob("*")) if p.is_file()]


def size_breakdown(root: Path):
    by_ext = collections.defaultdict(lambda: [0, 0])
    by_dir = collections.defaultdict(lambda: [0, 0])
    total_files = 0
    total_bytes = 0
    non_ascii = []
    non_nfc = []
    trailing_space = []
    lower_map = collections.defaultdict(list)
    hashes = collections.defaultdict(list)

    for p in walk_files(root):
        sz = p.stat().st_size
        rel = p.relative_to(root)
        rel_str = rel.as_posix()
        ext = p.suffix.lower() or "(no ext)"
        by_ext[ext][0] += 1
        by_ext[ext][1] += sz

        parts = rel.parts
        if len(parts) >= 2 and parts[0].lower() in ("audio", "graphics"):
            dkey = f"{parts[0]}/{parts[1]}"
        elif len(parts) >= 2:
            dkey = parts[0]
        else:
            dkey = "(root)"
        by_dir[dkey][0] += 1
        by_dir[dkey][1] += sz

        total_files += 1
        total_bytes += sz

        if any(ord(c) > 127 for c in rel_str):
            non_ascii.append(rel_str)
        if unicodedata.normalize("NFC", rel_str) != rel_str:
            non_nfc.append(rel_str)
        if any(part != part.strip() or " ." in part for part in parts):
            trailing_space.append(rel_str)
        lower_map[rel_str.lower()].append(rel_str)
        hashes[sha256_file(p)].append((rel_str, sz))

    case_collisions = {k: v for k, v in lower_map.items() if len(v) > 1}
    dup_groups = []
    dup_wasted_bytes = 0
    for h, items in hashes.items():
        if len(items) > 1:
            sz = items[0][1]
            dup_wasted_bytes += sz * (len(items) - 1)
            dup_groups.append({"size": sz, "count": len(items), "files": [x[0] for x in items]})
    dup_groups.sort(key=lambda x: x["size"] * (x["count"] - 1), reverse=True)

    return {
        "total_files": total_files,
        "total_bytes": total_bytes,
        "total_mb": round(total_bytes / 1048576, 2),
        "by_ext": {
            k: {"count": v[0], "bytes": v[1], "mb": round(v[1] / 1048576, 2)}
            for k, v in sorted(by_ext.items(), key=lambda kv: kv[1][1], reverse=True)
        },
        "by_dir": {
            k: {"count": v[0], "bytes": v[1], "mb": round(v[1] / 1048576, 2)}
            for k, v in sorted(by_dir.items(), key=lambda kv: kv[1][1], reverse=True)
        },
        "non_ascii_count": len(non_ascii),
        "non_ascii_samples": non_ascii[:20],
        "non_nfc_count": len(non_nfc),
        "space_quirk_files": trailing_space,
        "case_collisions": case_collisions,
        "internal_dup_groups": len(dup_groups),
        "internal_dup_wasted_bytes": dup_wasted_bytes,
        "internal_dup_top10": dup_groups[:10],
        "_hashes": {h: items[0] for h, items in hashes.items()},
    }


def extract_strings_from_marshal(obj, out_strings: set, visited=None):
    if visited is None:
        visited = set()
    oid = id(obj)
    if oid in visited:
        return
    if isinstance(obj, (bytes, bytearray)):
        try:
            s = obj.decode("utf-8")
        except UnicodeDecodeError:
            s = obj.decode("cp932", "ignore")
        if s:
            out_strings.add(s)
        return
    if isinstance(obj, str):
        if obj:
            out_strings.add(obj)
        return
    if isinstance(obj, (int, float, bool)) or obj is None:
        return
    visited.add(oid)
    if isinstance(obj, list):
        for x in obj:
            extract_strings_from_marshal(x, out_strings, visited)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            extract_strings_from_marshal(k, out_strings, visited)
            extract_strings_from_marshal(v, out_strings, visited)
    elif isinstance(obj, rm_marshal.RObject):
        for v in obj.ivars.values():
            extract_strings_from_marshal(v, out_strings, visited)
    elif isinstance(obj, rm_marshal.RUser):
        extract_strings_from_marshal(obj.value, out_strings, visited)


def analyze_data_and_refs(staged_dir: Path, scripts_dir: Path):
    data_dir = staged_dir / "Data"
    all_strings = set()
    rvdata_files = sorted(data_dir.glob("*.rvdata2"))
    data_raw_bytes = 0
    data_gz_bytes = 0

    system_info = {}
    sample_actors = []

    for p in rvdata_files:
        raw = p.read_bytes()
        data_raw_bytes += len(raw)
        data_gz_bytes += len(gzip.compress(raw, compresslevel=6))
        if p.name == "Scripts.rvdata2":
            continue
        try:
            obj = rm_marshal.loads(raw)
        except Exception as e:
            print(f"WARN failed marshal {p.name}: {e}", file=sys.stderr)
            continue
        extract_strings_from_marshal(obj, all_strings)
        if p.name == "System.rvdata2" and isinstance(obj, rm_marshal.RObject):
            def dec(v):
                if isinstance(v, bytes):
                    return v.decode("utf-8", "replace")
                return v
            terms = obj.ivars.get("@terms")
            term_cmds = []
            if isinstance(terms, rm_marshal.RObject):
                cmds = terms.ivars.get("@commands", [])
                term_cmds = [dec(c) for c in cmds[:10]]
            system_info = {
                "game_title": dec(obj.ivars.get("@game_title", b"")),
                "currency_unit": dec(obj.ivars.get("@currency_unit", b"")),
                "title1_name": dec(obj.ivars.get("@title1_name", b"")),
                "title2_name": dec(obj.ivars.get("@title2_name", b"")),
                "window_tone": repr(obj.ivars.get("@window_tone")),
                "terms_commands_sample": term_cmds,
            }
        elif p.name == "Actors.rvdata2" and isinstance(obj, list):
            for a in obj[1:8]:
                if isinstance(a, rm_marshal.RObject):
                    nm = a.ivars.get("@name", b"")
                    if isinstance(nm, bytes):
                        nm = nm.decode("utf-8", "replace")
                    if nm:
                        sample_actors.append(nm)

    # Also read scripts text and Kanji_CHS.dat
    script_texts = []
    script_strings = set()
    for sp in sorted(scripts_dir.glob("*.rb")):
        t = sp.read_text(encoding="utf-8", errors="replace")
        script_texts.append((sp.name, t))
        for m in re.finditer(r'"([^"\n]{1,120})"|\'([^\'\n]{1,120})\'', t):
            s = m.group(1) if m.group(1) is not None else m.group(2)
            if s:
                script_strings.add(s)

    # Unique Unicode characters used in Data/*.rvdata2 + scripts
    used_chars = set()
    for s in all_strings:
        used_chars.update(s)
    for _, t in script_texts:
        used_chars.update(t)
    kanji_dat = data_dir / "Kanji_CHS.dat"
    kanji_chars = set()
    if kanji_dat.is_file():
        try:
            kobj = rm_marshal.loads(kanji_dat.read_bytes())
            ks = set()
            extract_strings_from_marshal(kobj, ks)
            for s in ks:
                kanji_chars.update(s)
        except Exception as e:
            print(f"WARN Kanji_CHS.dat: {e}", file=sys.stderr)

    # Build lowercase token lookup for asset reference matching
    ref_tokens_exact = set()
    for s in all_strings | script_strings:
        s_nfc = unicodedata.normalize("NFC", s).strip()
        if not s_nfc:
            continue
        low = s_nfc.lower()
        ref_tokens_exact.add(low)
        # Also handle path forms like "Graphics/Pictures/foo" or "foo.png"
        if "/" in low or "\\" in low:
            base = low.replace("\\", "/").rsplit("/", 1)[-1]
            ref_tokens_exact.add(base)
            if "." in base:
                ref_tokens_exact.add(base.rsplit(".", 1)[0])
        elif "." in low:
            ref_tokens_exact.add(low.rsplit(".", 1)[0])

    # Also search inside longer text (e.g., Ruby note tags like <picture:foo> or event script commands)
    combined_corpus = "\n".join(all_strings | script_strings).lower()

    ref_stats = collections.defaultdict(lambda: {"ref_count": 0, "ref_bytes": 0, "unref_count": 0, "unref_bytes": 0, "unref_samples": []})
    for top in ("Audio", "Graphics", "Movies"):
        tdir = staged_dir / top
        if not tdir.is_dir():
            continue
        for p in walk_files(tdir):
            sz = p.stat().st_size
            rel = p.relative_to(staged_dir)
            dkey = f"{rel.parts[0]}/{rel.parts[1]}" if len(rel.parts) >= 2 else rel.parts[0]
            stem = unicodedata.normalize("NFC", p.stem).lower()
            name = unicodedata.normalize("NFC", p.name).lower()
            is_ref = (stem in ref_tokens_exact) or (name in ref_tokens_exact) or (stem in combined_corpus)
            st = ref_stats[dkey]
            if is_ref:
                st["ref_count"] += 1
                st["ref_bytes"] += sz
            else:
                st["unref_count"] += 1
                st["unref_bytes"] += sz
                if len(st["unref_samples"]) < 8:
                    st["unref_samples"].append((p.name, sz))

    # Count scripts ruby compatibility patterns
    compat_checks = {
        "Win32API": r"\bWin32API\b",
        "DL_or_Fiddle": r"\b(DL::|Fiddle::|require\s+['\"](dl|fiddle))",
        "File_exists_deprecated": r"\b(File|Dir)\.exists\?",
        "Fixnum_or_Bignum": r"\b(Fixnum|Bignum)\b",
        "Graphics_play_movie": r"play_movie",
        "Graphics_resize_screen": r"resize_screen",
        "File_open_or_write": r"File\.(open|write|delete|rename|exist)",
        "Dir_glob": r"Dir\.glob|Dir\[",
        "Font_assignments": r"Font\.default_name|\.font\.name\s*=",
        "Marshal_load_dump": r"Marshal\.(load|dump)",
        "RGSS_Audio_play": r"Audio\.(bgm|bgs|me|se)_play",
        "Dynamic_Cache_or_Audio": r"(Cache\.\w+|Audio\.\w+_play)\([^)]*#\{",
        "System_or_backtick_exec": r"\b(Kernel\.)?(system|exec|spawn)\s*\(|IO\.popen",
        "Net_or_Socket": r"\b(Net::|TCPSocket|UDPSocket|open-uri)",
        "Input_raw_or_mouse": r"Input\.(raw_key|mouse|trigger\?|press\?)",
    }
    compat_hits = {}
    for label, pat in compat_checks.items():
        rx = re.compile(pat)
        hits = []
        for sname, text in script_texts:
            for lineno, line in enumerate(text.splitlines(), 1):
                if rx.search(line):
                    hits.append(f"{sname}:{lineno}: {line.strip()[:120]}")
        compat_hits[label] = {"count": len(hits), "samples": hits[:15]}

    cjk_used = sum(1 for c in used_chars if 0x4E00 <= ord(c) <= 0x9FFF)
    cjk_with_kanji = sum(1 for c in (used_chars | kanji_chars) if 0x4E00 <= ord(c) <= 0x9FFF)

    return {
        "system_info": system_info,
        "sample_actors": sample_actors,
        "data_rvdata2_raw_bytes": data_raw_bytes,
        "data_rvdata2_gzip_bytes": data_gz_bytes,
        "unique_chars_data_scripts": len(used_chars),
        "unique_cjk_data_scripts": cjk_used,
        "unique_chars_with_kanji_dat": len(used_chars | kanji_chars),
        "unique_cjk_with_kanji_dat": cjk_with_kanji,
        "asset_refs_by_dir": {
            k: {
                "ref_count": v["ref_count"],
                "ref_mb": round(v["ref_bytes"] / 1048576, 2),
                "unref_count": v["unref_count"],
                "unref_mb": round(v["unref_bytes"] / 1048576, 2),
                "unref_samples": v["unref_samples"],
            }
            for k, v in sorted(ref_stats.items(), key=lambda kv: kv[1]["unref_bytes"], reverse=True)
        },
        "total_unref_bytes": sum(v["unref_bytes"] for v in ref_stats.values()),
        "total_ref_bytes": sum(v["ref_bytes"] for v in ref_stats.values()),
        "compat_hits": compat_hits,
    }


def analyze_media_details(staged_dir: Path):
    png_count = 0
    png_bytes = 0
    png_alpha_count = 0
    png_big = []
    wav_count = 0
    wav_bytes = 0
    wav_big = []
    mp3_count = 0
    mp3_bytes = 0
    ogg_count = 0
    ogg_bytes = 0
    ogv_files = []

    for p in walk_files(staged_dir):
        ext = p.suffix.lower()
        sz = p.stat().st_size
        rel = p.relative_to(staged_dir).as_posix()
        if ext == ".png":
            png_count += 1
            png_bytes += sz
            head = p.read_bytes()[:26]
            if len(head) >= 26 and head[:8] == b"\x89PNG\r\n\x1a\n":
                w, h, bd, ct = struct.unpack(">IIBB", head[16:26])
                if ct in (4, 6):
                    png_alpha_count += 1
                if sz >= 500_000:
                    png_big.append((rel, sz, f"{w}x{h}", ct))
        elif ext == ".wav":
            wav_count += 1
            wav_bytes += sz
            wav_big.append((rel, sz))
        elif ext == ".mp3":
            mp3_count += 1
            mp3_bytes += sz
        elif ext == ".ogg":
            ogg_count += 1
            ogg_bytes += sz
        elif ext == ".ogv":
            ogv_files.append((rel, sz))

    png_big.sort(key=lambda x: x[1], reverse=True)
    wav_big.sort(key=lambda x: x[1], reverse=True)
    return {
        "png": {"count": png_count, "mb": round(png_bytes / 1048576, 2), "with_alpha": png_alpha_count, "top10_largest": png_big[:10]},
        "wav": {"count": wav_count, "mb": round(wav_bytes / 1048576, 2), "top10_largest": wav_big[:10]},
        "mp3": {"count": mp3_count, "mb": round(mp3_bytes / 1048576, 2)},
        "ogg": {"count": ogg_count, "mb": round(ogg_bytes / 1048576, 2)},
        "ogv": ogv_files,
    }


def main():
    games_root = Path(sys.argv[1]).resolve()
    result = {}
    staged_hashes = {}
    for tag in ("bs1", "bs2"):
        raw = size_breakdown(games_root / tag)
        raw.pop("_hashes", None)
        staged = size_breakdown(games_root / f"{tag}-staged")
        staged_hashes[tag] = staged.pop("_hashes", {})
        data_refs = analyze_data_and_refs(games_root / f"{tag}-staged", games_root / f"{tag}-scripts")
        media = analyze_media_details(games_root / f"{tag}-staged")
        result[tag] = {
            "raw": raw,
            "staged": staged,
            "data_and_refs": data_refs,
            "media": media,
        }

    # Cross-game deduplication analysis (BS1 staged vs BS2 staged)
    shared = set(staged_hashes["bs1"].keys()) & set(staged_hashes["bs2"].keys())
    shared_bytes = sum(staged_hashes["bs1"][h][1] for h in shared)
    shared_by_dir = collections.defaultdict(lambda: [0, 0])
    for h in shared:
        rel, sz = staged_hashes["bs1"][h]
        top = rel.split("/")[0]
        shared_by_dir[top][0] += 1
        shared_by_dir[top][1] += sz
    result["cross_game_shared"] = {
        "unique_shared_blobs": len(shared),
        "shared_bytes": shared_bytes,
        "shared_mb": round(shared_bytes / 1048576, 2),
        "by_top_dir": {k: {"count": v[0], "mb": round(v[1] / 1048576, 2)} for k, v in sorted(shared_by_dir.items(), key=lambda kv: kv[1][1], reverse=True)},
    }
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
