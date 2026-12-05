#!/usr/bin/env python3
"""把 gecko profiler 导出的 profile.json 转成自包含 HTML 火焰图。

支持 gecko processed profile 格式（frameTable/stackTable/funcTable/stringTable，
samples.data 按 schema 列取 stack 与 time）。对每个线程构建调用树并按总耗时
绘制 icicle 火焰图；叶子帧标注名称与耗时占比。

用法:
    python3 tools/flame.py <profile.json> <输出.html> [线程名过滤正则]
"""
from __future__ import annotations

import html
import json
import re
import sys
from collections import defaultdict


def frame_name(thread: dict, loc_idx) -> str:
    ft = thread["frameTable"]["data"]
    st = thread["stringTable"]
    if loc_idx is None:
        return "(no frame)"
    if loc_idx >= 0:
        return st[loc_idx] if loc_idx < len(st) else f"?{loc_idx}"
    func_idx = -loc_idx - 1
    fn = thread["funcTable"]["data"][func_idx]
    name_idx = fn[0]
    return st[name_idx] if name_idx < len(st) else f"?func{func_idx}"


def col(frame_loc) -> int:
    # funcTable schema 列序: [location, isJS, relevantForJS, resource, ...]
    if frame_loc is not None and frame_loc < 0:
        return thread_func_col
    return 1  # isJS 列占位（实际在 build 时按 schema 解析）


def build_tree(thread: dict, samples: list[tuple[int, float]]) -> dict:
    """返回 {name: {"self": ms, "children": {}}} 树，含虚拟根。"""
    root = {"self": 0.0, "total": 0.0, "children": {}}
    stack_table = thread["stackTable"]["data"]
    for stack_id, weight in samples:
        # 沿 prefix 链展开帧序列（root → leaf）
        chain = []
        sid = stack_id
        while sid is not None and sid >= 0:
            prefix, frame = stack_table[sid]
            chain.append(frame)
            sid = prefix
        node = root
        for frame in reversed(chain):  # 根在前
            name = frame_name(thread, frame)
            node = node["children"].setdefault(name, {"self": 0.0, "total": 0.0, "children": {}})
        node["self"] += weight
    return root


def roll_totals(node: dict) -> float:
    node["total"] = node["self"] + sum(roll_totals(c) for c in node["children"].values())
    return node["total"]


PALETTE = [
    "#f6c04d", "#e88a4d", "#d95f76", "#a35cc0", "#5f7ec7", "#3fa0a8",
    "#6fb96a", "#c9b03f", "#e07d5a", "#7f9fd1",
]


def render_svg(node: dict, width: float, x: float, y: float, total: float,
               depth: int, out: list, max_depth: int, root_total: float) -> None:
    if depth > max_depth or node["total"] <= 0:
        return
    frac = node["total"] / root_total if root_total else 0
    w = width * frac
    if w < 1.0:
        return
    h = 16
    color = PALETTE[depth % len(PALETTE)]
    name = node["name"] if hasattr(node, "name") else node.get("_name", "?")
    out.append(
        f'<g><rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h}" fill="{color}" '
        f'stroke="#00000022"><title>{html.escape(name)} — {node["total"]:.0f}ms '
        f'({frac*100:.1f}%)</title></rect>'
        f'<text x="{x+3:.1f}" y="{y+h-4:.1f}" font-size="10" fill="#1a1a1a" '
        f'clip-path="none">{html.escape(name[:max(4, int(w/6.2))])}</text></g>'
    )
    child_x = x
    for child in sorted(node["children"].values(), key=lambda c: -c["total"]):
        cw = width * (child["total"] / root_total if root_total else 0)
        render_svg(child, width, child_x, y + h, depth, out, max_depth, root_total) if False else None
        render_node(child, cw, child_x, y + h, depth + 1, out, max_depth, root_total)
        child_x += cw


def render_node(node: dict, width: float, x: float, y: float, depth: int,
                out: list, max_depth: int, root_total: float) -> None:
    if depth > max_depth or width < 1.0 or node["total"] <= 0:
        return
    h = 16
    color = PALETTE[depth % len(PALETTE)]
    name = node["_name"]
    frac = node["total"] / root_total if root_total else 0
    out.append(
        f'<g><rect x="{x:.1f}" y="{y:.1f}" width="{width:.1f}" height="{h}" fill="{color}" '
        f'stroke="#00000022"><title>{html.escape(name)} — {node["total"]:.0f}ms '
        f'({frac*100:.1f}%) self={node["self"]:.0f}ms</title></rect>'
        f'<text x="{x+3:.1f}" y="{y+h-4:.1f}" font-size="10" fill="#1a1a1a">'
        f'{html.escape(name[:max(4, int(width/6.2))])}</text></g>'
    )
    cx = x
    for child in sorted(node["children"].values(), key=lambda c: -c["total"]):
        cw = width * (child["total"] / root_total) if root_total else 0
        render_node(child, cw, cx, y + h, depth + 1, out, max_depth, root_total)
        cx += cw


def attach_names(node: dict, default: str = "(root)") -> None:
    node["_name"] = default
    for name, child in node["children"].items():
        attach_names(child, name)


def thread_ms(thread: dict) -> tuple[list[tuple[int, float]], float, float]:
    samples_schema = thread["samples"]["schema"]
    stack_col = samples_schema["stack"]
    time_col = samples_schema["time"]
    dur_col = samples_schema.get("weight") or samples_schema.get("duration")
    data = thread["samples"]["data"]
    pairs = []
    for row in data:
        stack = row[stack_col]
        if stack is None:
            continue
        t = row[time_col] or 0.0
        if dur_col is not None and row[dur_col]:
            w = float(row[dur_col])
        else:
            w = 1.0
        pairs.append((stack, w))
    # 时间跨度（ms）
    times = [row[time_col] for row in data if row[time_col] is not None]
    span = (max(times) - min(times)) if times else 0.0
    return pairs, span, sum(p[1] for p in pairs)


def main() -> None:
    src, dst = sys.argv[1], sys.argv[2]
    name_filter = sys.argv[3] if len(sys.argv) > 3 else ""
    profile = json.load(open(src))
    threads = profile.get("threads", [])

    sections = []
    picked = [t for t in threads if len(t.get("samples", {}).get("data", [])) > 200]
    if name_filter:
        picked = [t for t in picked if re.search(name_filter, t.get("name", ""))]
    picked.sort(key=lambda t: -len(t["samples"]["data"]))

    summary_rows = []
    for thread in picked[:8]:
        name = f'{thread.get("name")} [{thread.get("processType","?")}]'
        pairs, span, total_weight = thread_ms(thread)
        if not pairs:
            continue
        tree = build_tree(thread, pairs)
        roll_totals(tree)
        attach_names(tree, name)
        out = []
        render_node(tree, 1180, 10, 22, 0, out, 14, tree["total"])
        svg_body = "\n".join(out)
        # self-time top
        def collect(node, acc):
            acc.append((node["_name"], node["self"]))
            for c in node["children"].values():
                collect(c, acc)
        acc = []
        collect(tree, acc)
        tops = sorted(acc, key=lambda kv: -kv[1])[:10]
        tops_html = "".join(
            f"<tr><td>{html.escape(n[:80])}</td><td>{v:.0f}ms</td>"
            f"<td>{100.0*v/max(tree['total'],1e-9):.1f}%</td></tr>"
            for n, v in tops if v > 0)
        sections.append(f"""
<h2>{html.escape(name)}</h2>
<p>samples={len(pairs)} · 覆盖 {span:.0f}ms · 树总权重 {tree['total']:.0f}ms</p>
<svg width="1200" height="{22+15*16}">{svg_body}</svg>
<table border="1" cellpadding="4" style="border-collapse:collapse;font-size:12px">
<tr><th>self-time 函数</th><th>耗时</th><th>占比</th></tr>{tops_html}</table>
""")

    html_doc = f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>Firefox CPU 火焰图</title>
<style>body{{font-family:-apple-system,'Segoe UI',sans-serif;margin:20px;background:#fafafa}}
h2{{margin:18px 0 6px}} p{{color:#555;font-size:13px;margin:4px 0}}
svg{{background:#fff;border:1px solid #ddd}}</style></head><body>
<h1>Gecko Profiler 火焰图</h1>
<p>来源 {html.escape(src)} · 由 tools/flame.py 生成 · 悬停看完整函数名与耗时</p>
{''.join(sections)}
</body></html>"""
    open(dst, "w", encoding="utf-8").write(html_doc)
    print(f"threads rendered: {len(sections)} -> {dst}")


if __name__ == "__main__":
    main()
