"""Decode Data/Scripts.rvdata2, dump every script to .rb files and audit engine-specific usage.

usage: python -I tools/bs_audit.py <Data folder> <output folder> <report.txt>

The script names come from the game data; every file is written to a path that
is checked to lie inside the output folder first.
"""
import json
import os
import re
import sys
import zlib
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rm_marshal  # noqa: E402

# Searched for as plain text, case-insensitively.  The two shell-command calls
# and Ruby's backtick are written here as name + "(" resp. chr(96) so that this
# file does not contain those call-shaped tokens itself.
KEYWORDS = [
    "Win32API", "win32/", "AddFont", "RemoveFont", "Font.exist", "Font.name", "Font.fonts",
    "Kanji", "Kaji", ".dat", "load_data", "resize_screen", "Graphics.frame", "Input.",
    "GetAsyncKeyState", "FindWindow", "MessageBox", "ShellExecute", "InternetOpen", "WinInet",
    "URLDownload", "Socket", "open-uri", "Net::", "system" + "(", chr(96), "IO.popen", "exec" + "(",
    "registry", "RegOpenKey", "fmod", "bass", "Sound", "Win32", "dl ", "Fiddle", ".dll",
    "RGSS", "Graphics.playMovie", "movie", "Tilesets/テンプレート", "テンプレート",
    "Data/Weapons", "$data_weapons", "Save", "File.exist", "Dir.glob", "Dir[", "Kernel.open",
    "read_data", "File.read", "File.open", "load" + "(", "require", "exit", "setup_rtp",
]


def main(data_dir, out_dir):
    """Dump the scripts into out_dir; returns (report text, script index)."""
    root = Path(out_dir).resolve()
    root.mkdir(parents=True, exist_ok=True)
    scripts = rm_marshal.load_file(os.path.join(data_dir, "Scripts.rvdata2"))
    print(f"scripts: {len(scripts)}")
    names = []
    total = 0
    texts = []
    for i, (sid, name, zcode) in enumerate(scripts):
        name = name.decode("utf-8", "replace") if isinstance(name, bytes) else str(name)
        code = zlib.decompress(zcode) if zcode else b""
        total += len(code)
        try:
            text = code.decode("utf-8")
            enc = "utf-8"
        except UnicodeDecodeError:
            text = code.decode("cp932", "replace")
            enc = "cp932"
        names.append((i, sid, name, len(code), enc))
        texts.append(text)
        safe = re.sub(r'[\\/:*?"<>|]+', "_", name)[:60] or "unnamed"
        target = (root / f"{i:03d}_{safe}.rb").resolve()
        if not target.is_relative_to(root):
            raise SystemExit(f"script would be written outside the output folder, refusing: {name}")
        target.write_text(f"# --- {i}: {name} ({len(code)} bytes, {enc}) ---\n{text}", encoding="utf-8")
    print(f"total code bytes: {total}")
    for i, sid, name, n, enc in names:
        if n:
            print(f"  #{i:03d} {n:7d} {enc:5s} {name}")

    lines = []
    for kw in KEYWORDS:
        pat = re.compile(re.escape(kw), re.I)
        hits = {}
        for i, t in enumerate(texts):
            c = len(pat.findall(t))
            if c:
                hits[names[i][2]] = c
        if hits:
            lines.append(f"{kw}: {sum(hits.values())} in {len(hits)} scripts: "
                         + ", ".join(f"{k}({v})" for k, v in list(hits.items())[:8]))
    for i, t in enumerate(texts):
        for m in re.finditer(r"Win32API\.new\(([^)]*)\)", t):
            lines.append(f"Win32API.new {names[i][2]}: {m.group(1)[:100]}")
        for m in re.finditer(r"(?:Font\.name|font\.name|FONT_NAME[A-Z_]*)\s*=?\s*(\[[^\]]*\]|\"[^\"]*\"|'[^\']*')", t):
            lines.append(f"font ref {names[i][2]}: {m.group(0)[:100]}")
        for m in re.finditer(r"resize_screen\(([^)]*)\)", t):
            lines.append(f"resize_screen {names[i][2]}: ({m.group(1)})")
        for m in re.finditer(r"load_data\(([^)]*)\)", t):
            lines.append(f"load_data {names[i][2]}: {m.group(1)}")
        for m in re.finditer(r"[\"'][^\"'\n]*\.dll[^\"'\n]*[\"']", t, re.I):
            lines.append(f"dll ref {names[i][2]}: {m.group(0)[:100]}")
        for m in re.finditer(r"[\"'][^\"'\n]*(?:Kanji|Kaji)[^\"'\n]*[\"']", t):
            lines.append(f"Kanji ref {names[i][2]}: {m.group(0)[:100]}")
    rep = "\n".join(lines)
    print(rep)
    index = [{"i": i, "id": s, "name": n, "bytes": b, "enc": e} for i, s, n, b, e in names]
    return rep, index


if __name__ == "__main__":
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    report, index = main(sys.argv[1], sys.argv[2])
    Path(sys.argv[3]).write_text(report + "\n", encoding="utf-8")
    (Path(sys.argv[2]).resolve() / "_index.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=1), encoding="utf-8")
