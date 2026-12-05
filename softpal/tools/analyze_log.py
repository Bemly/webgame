#!/usr/bin/env python3
"""分析 ffprobe/zenprobe 采集的 console.log：按帧窗口聚合 wasm trace 事件，
量化每帧里 sprite-draw / font-rasterize / text / 其它 的耗时占比。

页面内相对毫秒由探针写为 [+Nms]，日志行格式:
    [+12345ms] [log] [DEBUG] pal_vm::xxx: [trace-...] ...
"""
from __future__ import annotations

import re
import sys
from collections import defaultdict

LINE = re.compile(r"\[\+(\d+)ms\] \[\w+\] \[(?:DEBUG|INFO|WARN|ERROR)\] ([\w:]+): (.*)")


def main(path: str) -> None:
    events = []
    for raw in open(path, encoding="utf-8"):
        m = LINE.match(raw.strip())
        if not m:
            continue
        ts, mod, msg = int(m.group(1)), m.group(2), m.group(3)
        kind = "?"
        if "[trace-sprite-draw]" in msg:
            kind = "sprite-draw"
        elif "[trace-font] rasterize" in msg:
            kind = "font-rasterize"
        elif "[trace-text]" in msg:
            kind = "text-cmd"
        elif "[trace-text-resolve]" in msg:
            kind = "text-resolve"
        elif "[trace-video]" in msg:
            kind = "video"
        elif "[trace-audio" in msg:
            kind = "audio"
        elif "[trace-input" in msg:
            kind = "input"
        events.append((ts, kind, mod, msg[:90]))

    if not events:
        print("no trace events")
        return

    # 帧窗口：sprite-draw 每帧至少一次且以 background 优先级 -4999/4999 出现；
    # 简化：把间隔 > 200ms 的 idle 切开，窗口 = 相邻 sprite-draw 组
    print(f"events={len(events)} span={events[-1][0]-events[0][0]}ms")

    # 每类事件的时间戳间隔统计（log 稠密 ≈ CPU 被该类占满）
    by_kind = defaultdict(list)
    for ts, kind, _, _ in events:
        by_kind[kind].append(ts)
    for kind, tss in sorted(by_kind.items(), key=lambda kv: -len(kv[1])):
        gaps = [b - a for a, b in zip(tss, tss[1:]) if 0 < b - a < 300]
        gaps.sort()
        if gaps:
            total = sum(gaps)
            print(f"{kind:15s} n={len(tss):7d} span={tss[-1]-tss[0]:8d}ms "
                  f"gap p50={gaps[len(gaps)//2]:4d} p90={gaps[int(len(gaps)*0.9)]:4d} "
                  f"max={gaps[-1]:5d} sum={total:9d}ms")

    # 帧耗时近似：连续两个 sprite-draw 背景帧标志（priority=-4999）之间的间隔
    bg = [ts for ts, kind, _, msg in events if kind == "sprite-draw" and "priority=-4999" in msg]
    frames = [b - a for a, b in zip(bg, bg[1:]) if 5 < b - a < 500]
    frames.sort()
    if frames:
        n = len(frames)
        print(f"\nframe(bg-to-bg) n={n} p50={frames[n//2]}ms p90={frames[int(n*0.9)]}ms "
              f"p99={frames[int(n*0.99)]}ms max={frames[-1]}ms avg={sum(frames)/n:.0f}ms")
        buckets = [(16, "<=16.7ms(60fps)"), (33, "<=33ms(30fps)"), (66, "<=66ms(15fps)"), (999, ">66ms")]
        lo = 0
        for hi, label in buckets:
            c = sum(1 for f in frames if lo < f <= hi)
            print(f"  {label:18s} {c:6d} ({100.0*c/n:.1f}%)")
            lo = hi


if __name__ == "__main__":
    main(sys.argv[1])
