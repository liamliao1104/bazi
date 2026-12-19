"""终端/文本渲染器。

把 `BaziChart` 渲染为人类可读的文本或 Markdown。
CLI 与 Skill 适配器共用，保证不同入口的展示口径一致。
"""

from __future__ import annotations

import unicodedata
from collections.abc import Callable

from ..domain.models.chart import BaziChart
from ..domain.models.pillar import Pillar

__all__ = ["render_text", "render_markdown", "display_width", "pad"]

_COL = 14  # 四柱表格列宽（按等宽字符计）


def display_width(text: str) -> int:
    """计算字符串在等宽终端中的显示宽度（CJK 字符占两格）。"""
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1 for ch in text)


def pad(text: str, width: int, align: str = "^") -> str:
    """按显示宽度补空格，解决中英文混排对不齐的问题。"""
    text = str(text)
    space = max(0, width - display_width(text))
    if align == "<":
        return text + " " * space
    if align == ">":
        return " " * space + text
    left = space // 2
    return " " * left + text + " " * (space - left)


def render_text(chart: BaziChart, *, show_extras: bool = True) -> str:
    """纯文本排盘结果（等宽字体下对齐良好）。"""
    lines: list[str] = []
    profile = chart.profile
    cal = chart.calendar

    lines.append("═" * 46)
    lines.append("  八 字 排 盘")
    lines.append("═" * 46)
    lines.append(f"出生：{cal.clock_time:%Y-%m-%d %H:%M:%S}  {profile.location.display_name}")
    lines.append(f"性别：{profile.gender_label}")
    lines.append(
        f"真太阳时：{cal.true_solar_time:%Y-%m-%d %H:%M:%S}"
        f"（经度 {cal.longitude_offset_minutes:+.1f} 分，均时差 {cal.equation_of_time_minutes:+.1f} 分）"
    )
    if cal.dst_offset_hours:
        lines.append(f"夏令时修正：-{cal.dst_offset_hours:g} 小时")
    lines.append(f"节令：{cal.solar_term}（交节 {cal.jie_start_time:%Y-%m-%d %H:%M:%S}）")
    lines.append("")

    lines.append("")
    total = _COL * 4 + 8
    lines.append("─" * total)
    lines.append(pad("", 8) + "".join(pad(p.role.label, _COL) for p in chart.ordered_pillars))
    lines.append("─" * total)
    rows: list[tuple[str, Callable[[Pillar], str]]] = [
        ("主星", lambda p: p.ten_god),
        ("天干", lambda p: p.stem_name),
        ("地支", lambda p: p.branch_name),
        ("藏干", lambda p: "/".join(h.stem_name for h in p.hidden_stems)),
        ("副星", lambda p: "/".join(h.ten_god for h in p.hidden_stems)),
        ("星运", lambda p: p.star_stage),
        ("自坐", lambda p: p.self_stage),
        ("纳音", lambda p: p.na_yin or "-"),
    ]
    for label, extractor in rows:
        cells = "".join(pad(extractor(p), _COL) for p in chart.ordered_pillars)
        lines.append(pad(label, 8) + cells)
    lines.append("─" * total)
    lines.append(f"八字：{chart.eight_characters}")
    lines.append(f"日主：{chart.day_master_name}（{chart.day_master_element}）")
    lines.append(
        "五行：" + "  ".join(f"{k}{v:.1f}%" for k, v in chart.element_weights.items())
    )

    if chart.luck_start:
        lines.append("")
        lines.append(f"起运：{chart.luck_start.description}　{chart.luck_start.direction_label}")
        steps = [f"{c.start_age:>2}岁 {c.name}" for c in chart.luck_cycles[:8]]
        lines.append("大运（虚岁）：" + "  ".join(steps))

    if show_extras and chart.extras:
        extras = chart.extras
        if "kongWang" in extras:
            lines.append("")
            lines.append(f"空亡：{extras['kongWang']['day']['description']}")
        if "shenSha" in extras:
            items = extras["shenSha"]["items"]
            lines.append("")
            lines.append(f"神煞（{len(items)} 项）：")
            for item in items:
                positions = "、".join(f"{h['position']}{h['symbol']}" for h in item["hits"])
                lines.append(f"  · {item['name']}（{item['category']}）：{positions}")

    lines.append("═" * 46)
    return "\n".join(lines)


def render_markdown(chart: BaziChart) -> str:
    """Markdown 版排盘结果（适合直接贴进文档或对话）。"""
    profile = chart.profile
    cal = chart.calendar
    out: list[str] = []

    out.append("## 八字排盘")
    out.append("")
    out.append(f"- **出生时间**：{cal.clock_time:%Y-%m-%d %H:%M:%S}")
    out.append(f"- **出生地**：{profile.location.display_name}")
    out.append(f"- **性别**：{profile.gender_label}")
    out.append(
        f"- **真太阳时**：{cal.true_solar_time:%Y-%m-%d %H:%M:%S}"
        f"（经度差 {cal.longitude_offset_minutes:+.1f} 分，均时差 {cal.equation_of_time_minutes:+.1f} 分）"
    )
    out.append(f"- **节令**：{cal.solar_term}（交节于 {cal.jie_start_time:%Y-%m-%d %H:%M:%S}）")
    if cal.dst_offset_hours:
        out.append(f"- **夏令时修正**：-{cal.dst_offset_hours:g} 小时")
    out.append("")
    out.append(
        f"**八字：`{chart.eight_characters}`**　"
        f"日主 {chart.day_master_name}（{chart.day_master_element}）"
    )
    out.append("")

    out.append("| 项目 | 年柱 | 月柱 | 日柱 | 时柱 |")
    out.append("| --- | --- | --- | --- | --- |")
    out.append("| 主星 | " + " | ".join(p.ten_god for p in chart.ordered_pillars) + " |")
    out.append("| 天干 | " + " | ".join(p.stem_name for p in chart.ordered_pillars) + " |")
    out.append("| 地支 | " + " | ".join(p.branch_name for p in chart.ordered_pillars) + " |")
    out.append(
        "| 藏干 | "
        + " | ".join("/".join(h.stem_name for h in p.hidden_stems) for p in chart.ordered_pillars)
        + " |"
    )
    out.append(
        "| 副星 | "
        + " | ".join("/".join(h.ten_god for h in p.hidden_stems) for p in chart.ordered_pillars)
        + " |"
    )
    out.append("| 星运 | " + " | ".join(p.star_stage for p in chart.ordered_pillars) + " |")
    out.append("| 自坐 | " + " | ".join(p.self_stage for p in chart.ordered_pillars) + " |")
    out.append("| 纳音 | " + " | ".join(p.na_yin or "-" for p in chart.ordered_pillars) + " |")
    out.append("")

    out.append("### 五行力量")
    out.append("")
    out.append("| 五行 | " + " | ".join(chart.element_weights) + " |")
    out.append("| --- |" + " --- |" * len(chart.element_weights))
    out.append("| 占比 | " + " | ".join(f"{v:g}%" for v in chart.element_weights.values()) + " |")
    out.append("")

    if chart.luck_start:
        out.append("### 大运")
        out.append("")
        out.append(f"{chart.luck_start.description}（{chart.luck_start.direction_label}）")
        out.append("")
        out.append("| " + " | ".join(f"{c.start_age}岁" for c in chart.luck_cycles) + " |")
        out.append("|" + " --- |" * len(chart.luck_cycles))
        out.append("| " + " | ".join(c.name for c in chart.luck_cycles) + " |")
        out.append("")
        if chart.annual_lucks:
            out.append("### 流年")
            out.append("")
            out.append("| " + " | ".join(str(a.year) for a in chart.annual_lucks) + " |")
            out.append("|" + " --- |" * len(chart.annual_lucks))
            out.append("| " + " | ".join(a.name for a in chart.annual_lucks) + " |")
            out.append("")

    items = (chart.extras or {}).get("shenSha", {}).get("items") or []
    if items:
        out.append("### 神煞")
        out.append("")
        out.append("| 神煞 | 类别 | 位置 |")
        out.append("| --- | --- | --- |")
        for item in items:
            positions = "、".join(f"{h['position']}{h['symbol']}" for h in item["hits"])
            out.append(f"| {item['name']} | {item['category']} | {positions} |")
        out.append("")

    return "\n".join(out)
