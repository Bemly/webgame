#!/usr/bin/env python3
"""修补脚本里被改成常量 0 的循环条件（汉化补丁的「跳过标题」痕迹）。

背景
----
「転性魔王さまは勇者に勝てない！」的 AI 汉化补丁把 SCRIPT.SRC 重新编译过，
其中主标题等待循环的条件操作数被写成 `imm(0)`：

    jf_point  end, imm(0)     ; 恒假 → 直接跳出去
      wait_sync_step
      jmp     loop
    end:

原版同位置是 `imm(1)`（恒真 → 每帧等一帧地死循环，靠按钮回调跳出）。
结果：开机/回到标题时只闪一帧标题就自动进正文。

判据（精确、无兜底）
--------------------
`jf_point` 操作码的第二个操作数为 0（`imm(0)`），且紧接的指令是
`extcall (7,5)`（wait_sync_step）—— 这种「恒假 + 紧跟帧同步」的组合只可能是
被清零的循环条件；原版脚本里不存在任何 `jf imm(0)`。

用法
----
    python3 tools/fix_title_loop.py --check "<游戏目录>/data/SCRIPT.SRC"
    python3 tools/fix_title_loop.py --fix   "<游戏目录>/data/SCRIPT.SRC"

`--fix` 会先写 `<文件>.titleloop.bak`（已存在则不覆盖），只改那 4 字节。
"""
from __future__ import annotations

import shutil
import struct
import sys

JF_POINT = 0x0001000A
EXT_WAIT_SYNC_STEP = 0x00070005
PATCH = struct.pack("<I", 1)


def scan(path: str) -> list[tuple[int, int]]:
    blob = open(path, "rb").read()
    hits: list[tuple[int, int]] = []
    for off in range(0, len(blob) - 16, 4):
        if struct.unpack_from("<I", blob, off)[0] != JF_POINT:
            continue
        point = struct.unpack_from("<I", blob, off + 4)[0]
        cond = struct.unpack_from("<I", blob, off + 8)[0]
        if cond != 0:
            continue
        # jf 后必须是 wait_sync_step 的 extcall（opcode + raw），否则无法判定
        if struct.unpack_from("<I", blob, off + 12)[0] != 0x00010017:
            continue
        if struct.unpack_from("<I", blob, off + 16)[0] != EXT_WAIT_SYNC_STEP:
            continue
        hits.append((off, point))
    return hits


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    fix = "--fix" in sys.argv
    check = "--check" in sys.argv or not fix
    if len(args) != 1:
        print(__doc__)
        return 2
    path = args[0]
    hits = scan(path)
    if not hits:
        print(f"[title-loop] {path}: 未发现常量 0 的循环条件")
        return 0
    for off, point in hits:
        cond_pc = off + 8 + 12  # SCRIPT_CODE_BASE(12) + 文件偏移
        print(f"[title-loop] jf_point @file 0x{off:X} (pc 0x{off + 12:X}) "
              f"target=point {point} cond=imm(0)  ← 标题循环被跳过")
        if fix:
            print(f"[title-loop]   改写 0x{off + 8:X} 的 4 字节 → imm(1) (pc 0x{cond_pc:X})")
    if check or not fix:
        print("[title-loop] 只检查；加 --fix 应用修补")
        return 1
    backup = path + ".titleloop.bak"
    try:
        open(backup, "xb").close()
        shutil.copyfile(path, backup)
    except FileExistsError:
        pass
    blob = bytearray(open(path, "rb").read())
    for off, _ in hits:
        blob[off + 8:off + 12] = PATCH
    open(path, "wb").write(blob)
    print(f"[title-loop] 已修补 {len(hits)} 处；备份 {backup}")
    print("[title-loop] 记得重新打包：python3 tools/pack_game.py \"<游戏目录>\"")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
