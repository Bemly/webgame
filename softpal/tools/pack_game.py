#!/usr/bin/env python3
"""把游戏目录打成纯静态分发包：game.spk（逐条目压缩）+ game.json（清单）。

容器格式 SPK1：game.spk 是各条目压缩帧首尾相接，索引在 game.json 里，
用 (offset, clen, raw, method) 定位；重复内容（字体别名）共享同一段字节。

method：0 = 原样存储，1 = zstd 帧，2 = brotli 流。默认 brotli。

压缩器：
  brotli（默认）`-q 11` 最高质量档，不指定 --lgwin，窗口由 brotli 按输入自动
      选择（<= 16 MiB），实测 Zen/Firefox 的 DecompressionStream('brotli') 可解。
      比 zstd -19 整包小 1.41 MiB（0.80%），代价是编码慢约 10 倍。
  zstd（--codec=zstd）`-19 --zstd=wlog=23`：浏览器 DecompressionStream('zstd')
      限 window <= 8 MiB，wlog=24 会抛 "Frame requires too much memory for
      decoding"，所以不能加大窗口。

已压缩资源（ogg/mp4）压缩率低于 2% 时按原样存储（method=0）。

用法：
    pack_game.py <游戏目录> <输出目录>
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Iterator
import shutil
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

EXCLUDE_DIRS = {
    # save/ 是玩家自己的存档（汉化包里带着一份「CG/回想全开 + 通关存档」的
    # access.dat / save998.dat）。打进去会让新玩家一开局就全解锁，而且宿主
    # 侧的 IndexedDB/localStorage 存档与它冲突，所以不随包分发。
    "save",
    "DL版期間限定追加特典",
    "PC用ボイスアクセサリ20種セット",
    "ショートボイスドラマ「リリィと不思議な家電」",
    "htmlマニュアル",
}
STORE_THRESHOLD = 2.0
# method 编号（写进 game.json 的 m 字段，前端按它挑 DecompressionStream 格式）
METHOD_STORE = 0
METHOD_ZSTD = 1
METHOD_BROTLI = 2
DEFAULT_CODEC = "brotli"
FONT_ALIASES = ["fonts/game-ui.ttf", "fonts/game.ttf", "fonts/game-jp.ttf"]


EXCLUDE_ROOT_FILES = {
    "readme.md",
    "readme.txt",
    "startup_readme.txt",
    "winmm.ini",
}


def collect(root: str) -> list[tuple[str, str]]:
    out = []
    for base, dirs, names in os.walk(root):
        dirs[:] = sorted(d for d in dirs if not d.startswith(("_", ".")) and d not in EXCLUDE_DIRS)
        for name in sorted(names):
            if name.startswith("."):
                continue
            rel = os.path.relpath(os.path.join(base, name), root).replace(os.sep, "/")
            rel_lower = rel.lower()
            # 工具产物/备份不随包分发：titleloop.bak 是脚本修复前的备份,
            # *.offsets / *.utf8 是汉化工具的中间产物。
            if rel_lower.endswith((".bak", ".offsets", ".utf8")) or rel_lower in EXCLUDE_ROOT_FILES:
                continue
            # Windows 原生可执行文件与除 Pal.dll 外的 DLL 浏览器端完全用不到。
            if rel_lower.endswith(".exe"):
                continue
            if rel_lower.endswith(".dll") and rel_lower not in ("dll/pal.dll", "pal.dll"):
                continue
            full = os.path.join(base, name)
            if os.path.isfile(full):
                out.append((rel, full))
    return out


def sha1_file(path: str) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


TEXT_TABLE_MAGIC = re.compile(rb"[\$_]?TEXT_LIST__\d+%")


def text_records(blob: bytes) -> Iterator[bytes]:
    """Iterate the raw text bytes of each record in a plaintext TEXT.DAT.

    The header is `$TEXT_LIST__N%` padded with NULs to the first record; its
    length differs between releases (16 bytes for the older tables, 20 for the
    `_TEXT_LIST__7%` layout), so it is located by scanning rather than assumed.
    Hard-coding it parsed every record one field off and left the font subset
    without the glyphs the text actually needs.
    """
    match = TEXT_TABLE_MAGIC.match(blob)
    if not match:
        return
    position = match.end()
    while position < len(blob) and blob[position] == 0:
        position += 1
    while position + 4 <= len(blob):
        end = blob.find(b"\0", position + 4)
        if end < 0:
            break
        yield blob[position + 4:end]
        position = end + 1


def decode_text_table(blob: bytes) -> str:
    """Decode a plaintext TEXT.DAT with the encoding it is actually written in.

    UTF-8 releases are strict UTF-8 throughout; the older localized tables are
    Shift-JIS with private-use glyph mapping. Trying strict UTF-8 first keeps
    the codepoint set exact for the former and unchanged for the latter.
    """
    records = list(text_records(blob))
    try:
        return "".join(record.decode("utf-8") for record in records)
    except UnicodeDecodeError:
        return "".join(record.decode("shift_jis", "replace") for record in records)


def substitution_codepoints(root: str) -> set[int]:
    """AI 汉化 substitution 表的字符：显示文本是替换之后的，子集必须覆盖。

    `uif_config.json` 的 `character_substitution` 把表内源字符逐字换成目标字符
    （这→这、麼→么、堯→啊 …）在**运行时**生效，磁盘上的 TEXT.DAT 里没有这些
    目标字符。只按 TEXT.DAT 取码位会让字体缺一大片简体字：2 号实测「别这么
    过关啊」全被画成空白。
    """
    path = os.path.join(root, "uif_config.json")
    if not os.path.isfile(path):
        return set()
    try:
        config = json.loads(open(path, encoding="utf-8").read())
    except (OSError, ValueError):
        return set()
    table = config.get("character_substitution") or {}
    text = str(table.get("source_characters", "")) + str(table.get("target_characters", ""))
    return {ord(c) for c in text}


def used_codepoints(root: str) -> set[int]:
    """文本实际用到的码位，用来切字体子集。

    有 TEXT.DAT.utf8 时按真 Unicode 取（此时 alyce 的 cmap 直接指向正确字形）；
    否则按 TEXT.DAT 自身实际编码取。AI 汉化的字符替换表另行并入。
    """
    points: set[int] = set()
    for lo, hi in ((0x20, 0x7E), (0x3000, 0x303F), (0xFF01, 0xFF5E),
                   (0x2010, 0x201F), (0x2026, 0x2026), (0x00A0, 0x00FF)):
        points.update(range(lo, hi + 1))
    points.update(substitution_codepoints(root))

    utf8_text = os.path.join(root, "data", "TEXT.DAT.utf8")
    if os.path.isfile(utf8_text):
        # 主版 + 全部语言变体(TEXT.DAT.utf8.*)的码位都要进字体子集,
        # 否则悬浮窗切到另一个翻译版本时会缺字形。
        variants = [utf8_text]
        variants += [os.path.join(root, "data", f) for f in os.listdir(os.path.join(root, "data"))
                     if f.startswith("TEXT.DAT.utf8.")]
        for vpath in variants:
            blob = open(vpath, "rb").read()
            points.update(ord(c) for c in decode_text_table(blob))
        script = os.path.join(root, "data", "SCRIPT.SRC")
        if os.path.isfile(script):
            points.update(ord(c) for c in open(script, "rb").read().decode("cp932", "replace"))
        return points

    text_dat = os.path.join(root, "data", "TEXT.DAT")
    if os.path.isfile(text_dat):
        blob = open(text_dat, "rb").read()
        # 加密表（$ 开头但非明文）这里不猜解，交给调用方回退整份字体。
        if not TEXT_TABLE_MAGIC.match(blob):
            return points
        points.update(ord(c) for c in decode_text_table(blob))

    script = os.path.join(root, "data", "SCRIPT.SRC")
    if os.path.isfile(script):
        raw = open(script, "rb").read()
        if raw[:1] == b"$":
            raw = raw[0x10:]
        points.update(ord(c) for c in raw.decode("shift_jis", "replace"))
    return points


def subset_font(font_path: str, root: str, workdir: str) -> str:
    """按实际码位切字体；缺 fonttools 时直接报错，不静默发整份 4.4MB。"""
    points = used_codepoints(root)
    uni_path = os.path.join(workdir, "font-codepoints.txt")
    with open(uni_path, "w", encoding="utf-8") as fh:
        fh.write(",".join(f"U+{code:04X}" for code in sorted(points)))
    dst = os.path.join(workdir, "game-font-subset.ttf")
    subset_cmd = [shutil.which("pyftsubset")] if shutil.which("pyftsubset") else [sys.executable, "-m", "fontTools.subset"]
    subprocess.run(
        subset_cmd + [font_path, f"--unicodes-file={uni_path}", f"--output-file={dst}",
         "--drop-tables+=DSIG", "--recalc-bounds", "--no-hinting"],
        check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    print(f"[pack] 字体子集：{len(points)} 码位  {os.path.getsize(font_path):,} "
          f"-> {os.path.getsize(dst):,} 字节", flush=True)
    return dst


def compress(path: str, codec: str = DEFAULT_CODEC) -> tuple[bytes, int, int]:
    """返回 (写入 spk 的字节, 原始大小, method)。"""
    raw = os.path.getsize(path)
    if codec == "brotli":
        # -q 11 = 最高质量档；窗口交给 brotli 按输入自动选（<= 16 MiB），
        # 与 DecompressionStream('brotli') 的窗口上限一致，不需要手写 --lgwin。
        fd, tmp = tempfile.mkstemp(suffix=".br")
        os.close(fd)
        try:
            subprocess.run(
                ["brotli", "-q", "11", "-f", "-o", tmp, path],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            with open(tmp, "rb") as fh:
                blob = fh.read()
        finally:
            os.unlink(tmp)
        method = METHOD_BROTLI
    elif codec == "zstd":
        fd, tmp = tempfile.mkstemp(suffix=".zst")
        os.close(fd)
        try:
            subprocess.run(
                ["zstd", "-q", "-f", "-19", "--zstd=wlog=23", "--no-progress",
                 path, "-o", tmp],
                check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
            with open(tmp, "rb") as fh:
                blob = fh.read()
        finally:
            os.unlink(tmp)
        method = METHOD_ZSTD
    else:
        raise SystemExit(f"未知压缩器 {codec!r}，可选 brotli / zstd")
    if raw == 0 or 100.0 * (1 - len(blob) / raw) < STORE_THRESHOLD:
        with open(path, "rb") as fh:
            return fh.read(), raw, METHOD_STORE
    return blob, raw, method


def find_pal_dll(root: str, explicit: str | None) -> str | None:
    """Pal.dll 是游戏自带文件，不进仓库：参数优先，其次从游戏目录里找。"""
    if explicit:
        return os.path.abspath(explicit)
    for rel in ("_windows_only/dll/Pal.dll", "dll/Pal.dll", "_windows_only/dll/pal.dll"):
        candidate = os.path.join(root, *rel.split("/"))
        if os.path.isfile(candidate):
            return os.path.abspath(candidate)
    return None


def main() -> None:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = [a for a in sys.argv[1:] if a.startswith("--")]
    pal_flag = next((f.split("=", 1)[1] for f in flags if f.startswith("--pal-dll=")), None)
    codec = next((f.split("=", 1)[1] for f in flags if f.startswith("--codec=")), DEFAULT_CODEC)
    title_flag = next((f.split("=", 1)[1] for f in flags if f.startswith("--title=")), None)
    if codec not in ("brotli", "zstd"):
        raise SystemExit(f"--codec 只接受 brotli / zstd，收到 {codec!r}")
    print(f"[pack] 压缩器 {codec}", flush=True)

    root = os.path.abspath(args[0])
    outdir = os.path.abspath(args[1]) if len(args) > 1 else os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "games", os.path.basename(root.rstrip(os.sep)))
    )
    os.makedirs(outdir, exist_ok=True)
    workdir = tempfile.mkdtemp(prefix="sena-pack-")
    pal_dll = find_pal_dll(root, pal_flag)

    files = collect(root)

    # TEXT.DAT.utf8 是 text_to_utf8.py 的产物：用它顶替 data/TEXT.DAT，
    # 文本就是真 Unicode，引擎按 UTF-8 解码、字体按真码位切子集。
    utf8_text = os.path.join(root, "data", "TEXT.DAT.utf8")
    text_nls = "sjis"
    if os.path.isfile(utf8_text):
        files = [(n, utf8_text if n.lower() == "data/text.dat" else path) for n, path in files]
        files = [(n, path) for n, path in files if not n.lower().endswith(".utf8")]
        text_nls = "utf8"
        print("[pack] 使用 data/TEXT.DAT.utf8（真 Unicode），nls=utf8", flush=True)
        # Scripts address TEXT.DAT by original-SJIS byte offsets. Ship the
        # old->new offset table so the engine can translate before reading.
        offset_table = os.path.join(root, "data", "TEXT.DAT.offsets")
        if os.path.isfile(offset_table):
            files.append(("Text.dat.offsets", offset_table))
            print("[pack] 附带 Text.dat.offsets（原始偏移映射）", flush=True)
        else:
            print("[pack] 警告：缺少 TEXT.DAT.offsets，脚本偏移将失效", flush=True)

    # 文本语言变体(.gemini / .orig)由 collect() 直接收录——它们以变体后缀
    # 结尾,不触发 .utf8 / .offsets 的排除规则;主版 TEXT.DAT.utf8 / .offsets
    # 被排除并由上面的替换逻辑进包(nls=utf8 路径)。

    present = {n.lower() for n, _ in files}
    if "dll/pal.dll" not in present:
        if pal_dll:
            files.append(("dll/pal.dll", pal_dll))
        else:
            print("[pack] 警告：没找到 Pal.dll（游戏自带文件，仓库不提供）——", flush=True)
            print("[pack]       registered SoftPAL 扩展会降级为 Skip，用 --pal-dll 指定路径。", flush=True)
    # 汉化版文本是「SJIS 解码 + 补丁字体私用映射」：必须用游戏自带的 alyce，
    # 换成标准中文字体会把私用码位直接画成本字（繁体怪字）。
    # 字体按实际用到的码位切子集：4.4MB -> 约 0.44MB，映射关系原样保留。
    patch_font = next(
        (p for n, p in files
         if os.path.basename(n).lower() in ("alyce20241129.ttf", "alyce.ttf", "sc_font.ttf")),
        None,
    )
    if patch_font:
        web_font = subset_font(patch_font, root, workdir)
        files = [(n, web_font if os.path.abspath(p) == os.path.abspath(patch_font) else p)
                 for n, p in files]
    else:
        web_font = os.path.abspath(os.path.join(
            os.path.dirname(__file__), "..", "frontend", "fonts", "game-jp.ttf",
        ))
    if os.path.isfile(web_font):
        for alias in FONT_ALIASES:
            if alias.lower() not in present:
                files.append((alias, web_font))
    else:
        print(f"[pack] 警告：缺少字体 {web_font}", flush=True)

    print(f"[pack] {len(files)} 个条目，开始压缩…", flush=True)
    digests = {name: sha1_file(path) for name, path in files}
    unique = {}
    for name, path in files:
        unique.setdefault(digests[name], path)

    packed: dict[str, tuple[bytes, int, int]] = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = {pool.submit(compress, path, codec): digest for digest, path in unique.items()}
        done = 0
        for fut in futures:
            digest = futures[fut]
            blob, raw, method = fut.result()
            packed[digest] = (blob, raw, method)
            done += 1
            print(f"[pack] {done}/{len(unique)} {raw:>10} -> {len(blob):>10} "
                  f"{100*(1-len(blob)/max(raw,1)):5.1f}%  m={method}", flush=True)

    # 两个偏移必须分开：
    #   o = 在 game.spk 里的压缩帧位置（Range 下载用）
    #   r = 解压落盘后在大文件里的位置（引擎读取用）
    spk_path = os.path.join(outdir, "game.spk")
    offsets: dict[str, int] = {}
    raw_offsets: dict[str, int] = {}
    cursor = 0
    raw_cursor = 0
    with open(spk_path, "wb") as spk:
        for digest, (blob, raw, _method) in packed.items():
            offsets[digest] = cursor
            raw_offsets[digest] = raw_cursor
            spk.write(blob)
            cursor += len(blob)
            raw_cursor += raw

    entries = [{
        "p": name,
        "n": packed[digests[name]][1],
        "o": offsets[digests[name]],
        "r": raw_offsets[digests[name]],
        "c": len(packed[digests[name]][0]),
        "m": packed[digests[name]][2],
    } for name, _path in files]
    entries.sort(key=lambda e: e["p"].lower())

    total_raw = sum(v[1] for v in packed.values())
    # version 里带上 method：换压缩器后客户端必须重解包，不能只看 raw 大小。
    version = hashlib.sha1(
        "|".join(f'{e["p"]}:{e["n"]}:{e["m"]}' for e in entries).encode()
    ).hexdigest()[:16]
    manifest = {
        "format": "spk1",
        "version": version,
        "nls": text_nls,
        "title": title_flag or os.path.basename(root.rstrip(os.sep)),
        "raw": total_raw,
        "packed": cursor,
        "entries": entries,
    }
    with open(os.path.join(outdir, "game.json"), "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, ensure_ascii=False, separators=(",", ":"))

    # 若输出目录在 softpal/games/<slug> 下，同步刷新 games/index.json（便于纯静态托管无需后端）
    games_parent = os.path.dirname(outdir)
    if os.path.basename(games_parent) == "games":
        idx = []
        for entry in sorted(os.listdir(games_parent)):
            mf_path = os.path.join(games_parent, entry, "game.json")
            if os.path.isfile(mf_path):
                try:
                    mf = json.load(open(mf_path, encoding="utf-8"))
                    idx.append({
                        "id": entry,
                        "title": mf.get("title") or entry,
                        "packed": mf.get("packed", 0),
                        "raw": mf.get("raw", 0),
                        "version": mf.get("version", ""),
                        "nls": mf.get("nls", ""),
                    })
                except (OSError, ValueError):
                    pass
        with open(os.path.join(games_parent, "index.json"), "w", encoding="utf-8") as fh:
            json.dump(idx, fh, ensure_ascii=False, indent=2)

    print(f"\n[pack] 条目 {len(entries)}，唯一数据 {len(packed)} 份")
    print(f"[pack] 原始 {total_raw/1048576:.2f} MB -> 打包 {cursor/1048576:.2f} MB"
          f"（省 {100*(1-cursor/total_raw):.2f}%）")
    print(f"[pack] version={version}")
    shutil.rmtree(workdir, ignore_errors=True)


if __name__ == "__main__":
    main()
