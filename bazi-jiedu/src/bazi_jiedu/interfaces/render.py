"""报告 → Markdown / HTML / 纯文本。

为什么渲染放在接口层而不是领域层？

    领域层产出的是**结构**（`ReadingReport`），不是版式。
    把 Markdown 生成放进领域层，等于让领域层开始关心"标题用几级"
    "❌ 还是 ✗" 这类排版问题，将来要出小程序富文本、HTML、PDF
    就得在领域层里长出一堆分支。

放在接口层之后，渲染层成为**众多消费者之一**：
`/v1/readings/{id}/export?format=markdown`、CLI、复制到聊天窗口
都是它。Web 页与小程序不读它，而是直接消费 JSON 结构 ——
这恰恰是"报告结构稳定"的价值：每个前端都能按自己的方式呈现，
不必迁就某一种版式。

## 版式：像老师讲课，不像数据报表

每节的正文就是**断语与理由的成对排列**：

    1. 命主思路快、能变通。
       因为日主壬水，水主智，壬水流动不息。

早先那版把「依据」与「推导」拆成两段：读者先看一屏原始技术数据
（`weights=木=14.4 / 金=40.6`、`score=30.8`），再看一遍同样内容的复述。
现在两者合并成一条条「断什么 + 凭什么」，技术数据退回 JSON 层
（`evidence` 字段仍在，供接口消费方与校验链路使用，只是不进版面）。

读者要的是「为什么这么断」，不是「系统算了哪些数」。

## HTML 版的三条硬约束

1. **单文件自包含**：无 CDN、无外链字体、无外部 JS。报告里写着命主的
   生辰与命盘结构，任何一次外部资源请求都是一个泄漏面；而且单文件
   才能直接当附件发出去、离线打开。
2. **全部动态文本必须转义**：正文来自大模型，原样拼进 HTML 等于把它
   的输出版式当代码执行。`_esc` 覆盖每一个插值点，无一例外。
3. **脱敏复用同一份实现**：与 Markdown 共用 `report.redacted()`，
   绝不在这里再维护一份"哪些字段该擦"的清单。
"""

from __future__ import annotations

from collections.abc import Mapping
from html import escape as _html_escape
from typing import Any, Final

from ..domain.conventions import CONVENTIONS
from ..domain.models.report import (
    SECTION_UNAVAILABLE,
    Disclaimer,
    ReadingReport,
    SectionResult,
)
from ..domain.sections import section_set_key

__all__ = ["to_markdown", "to_plain_text", "to_html"]

_CN_NUMBERS: Final[tuple[str, ...]] = (
    "零", "一", "二", "三", "四", "五", "六", "七", "八", "九", "十",
    "十一", "十二", "十三", "十四", "十五", "十六", "十七", "十八", "十九", "二十",
)

# 报告标题随章节集变化。
#
# 趣味档必须让读者一眼看出"这是轻松版"：同一张盘的分析版语气完全不同，
# 标题一样的话，读者会拿逐条核对推演链条的标准来读它 —— 而趣味版
# 本来就不打算逐条展开。标题是读者一定会看到的唯一一句话，用它把预期摆正，
# 也是"让读者知道该用什么心态看这份东西"的一部分。
_SECTION_SET_TITLES: Final[dict[str, str]] = {
    "fun": "八字趣味解读",
}
_DEFAULT_REPORT_TITLE: Final[str] = "八字解读报告"


def _report_title(report: ReadingReport) -> str:
    """按报告所属的章节集取标题。未知取值回落到默认标题。"""
    return _SECTION_SET_TITLES.get(section_set_key(report.audience), _DEFAULT_REPORT_TITLE)


def to_markdown(report: ReadingReport, *, redacted: bool = True) -> str:
    """把报告渲染成 Markdown。

    `redacted` 默认为 True：导出是**离开服务控制**的动作，
    默认从严。要看完整的原始结构，显式传 `redacted=False`。

    脱敏在渲染**之前**完成，而不是在拼每一行时顺手判断 ——
    后者要求每个渲染函数都记得处理脱敏，漏掉一个（比如新加的
    "附录"）就会开一个静默的泄漏口。先把报告换成一版干净的，
    后面的渲染逻辑完全不必知道脱敏这回事。
    """
    if redacted:
        report = report.redacted()

    lines: list[str] = [f"# {_report_title(report)}", ""]
    lines += _header(report, redacted=redacted)
    lines += ["", "---", ""]

    for index, section in enumerate(report.sections, start=1):
        lines += _section(index, section, report)
        lines += ["", "---", ""]

    lines += _disclaimer(report.disclaimer)
    lines += ["", "---", "", _footer(report, redacted=redacted), ""]
    return "\n".join(lines).rstrip() + "\n"


def to_plain_text(report: ReadingReport, *, redacted: bool = True) -> str:
    """Markdown 的纯文本降级版：去掉标记符号，适合终端与聊天窗口。"""
    markdown = to_markdown(report, redacted=redacted)
    out: list[str] = []
    for line in markdown.splitlines():
        stripped = line.strip()
        if stripped in ("---", ""):
            out.append("")
            continue
        for prefix in ("#### ", "### ", "## ", "# "):
            if stripped.startswith(prefix):
                stripped = stripped[len(prefix) :]
                break
        stripped = stripped.replace("**", "").replace("`", "")
        stripped = stripped.replace("<details>", "").replace("</details>", "")
        stripped = stripped.replace("<summary>", "[").replace("</summary>", "]")
        out.append(stripped)
    # 折叠连续空行
    compacted: list[str] = []
    for line in out:
        if line == "" and compacted and compacted[-1] == "":
            continue
        compacted.append(line)
    return "\n".join(compacted).strip() + "\n"


# --------------------------------------------------------------------------- #
# HTML
# --------------------------------------------------------------------------- #

# 单文件自包含：只用系统字体栈，不引任何外部资源。
# 这不是"省事"——报告里写着命主的生辰与命盘结构，任何一个外链
# （CDN 的 CSS、Google Fonts、统计脚本）都是一次数据外发；
# 断网、内网、当附件发出去时，外链还会让页面变成裸文本。
_HTML_STYLE: Final[str] = """
:root { color-scheme: light; }
* { box-sizing: border-box; }
body {
  margin: 0; background: #f4f5f7; color: #1f2329;
  font: 16px/1.8 -apple-system, BlinkMacSystemFont, "PingFang SC",
        "Hiragino Sans GB", "Microsoft YaHei", system-ui, sans-serif;
}
main.report { max-width: 880px; margin: 0 auto; padding: 28px 18px 72px; }
header.masthead, section.chapter, footer.colophon {
  background: #fff; border: 1px solid #e5e7eb; border-radius: 12px;
  padding: 20px 24px; margin-bottom: 16px;
}
header.masthead { border-left: 4px solid #6d5bd0; }
h1 { font-size: 22px; margin: 0 0 10px; letter-spacing: .5px; }
h2 { font-size: 18px; margin: 0 0 14px; display: flex; align-items: center; gap: 10px; }
h3 { font-size: 15px; color: #4b5563; margin: 22px 0 10px; font-weight: 600; }
p { margin: 0 0 10px; }
.headline { font-size: 15px; color: #374151; }
.meta { font-size: 13px; color: #6b7280; margin-bottom: 0; }
.notice {
  margin-top: 12px; padding: 8px 12px; border-radius: 8px;
  background: #f3f4f6; font-size: 13px; color: #4b5563;
}
.notice--warn { background: #fef3c7; color: #92400e; }
.ord {
  display: inline-flex; align-items: center; justify-content: center;
  width: 24px; height: 24px; flex: 0 0 24px; border-radius: 50%;
  background: #ede9fe; color: #5b46c4; font-size: 13px; font-weight: 700;
}
.conclusion {
  border-left: 3px solid #6d5bd0; background: #faf9ff;
  padding: 12px 16px; border-radius: 0 8px 8px 0; margin-top: 18px;
}
.takeaway {
  font-size: 17px; font-weight: 600; color: #3b3b52;
  border-left: 3px solid #b7aee8; padding: 2px 0 2px 12px; margin: 0 0 18px;
}
.tag {
  display: inline-block; margin-right: 8px; padding: 1px 8px; border-radius: 4px;
  background: #6d5bd0; color: #fff; font-size: 12px; vertical-align: 2px;
}
ol.verdicts { margin: 0; padding-left: 22px; }
ol.verdicts > li { margin-bottom: 18px; }
ol.verdicts > li::marker { color: #9a8fe0; font-weight: 700; }
p.verdict { font-weight: 600; margin: 0 0 4px; font-size: 16px; }
p.because { margin: 0; color: #3f4450; }
p.counter {
  margin: 6px 0 0; padding: 6px 10px; border-radius: 4px;
  background: #f7f7fb; color: #4b5060; font-size: 14px;
}
p.counter .tag { background: #9aa0b4; }
.section-meta {
  margin: 18px 0 0; padding-top: 10px; border-top: 1px solid #f1f2f4;
  font-size: 12px; color: #9ca3af;
}
details.fold {
  margin-top: 16px; border: 1px solid #eceef1; border-radius: 8px;
  padding: 8px 14px; background: #fcfcfd;
}
details.fold > summary { cursor: pointer; font-size: 14px; color: #4b5563; }
details.fold dl { margin: 10px 0 4px; }
details.fold dt { font-weight: 600; font-size: 14px; margin-top: 10px; }
details.fold dd { margin: 2px 0 0; font-size: 14px; color: #4b5563; }
details.fold ul { margin: 10px 0 4px; padding-left: 20px; font-size: 14px; color: #4b5563; }
.fold--warn summary { color: #92400e; }
p.empty { color: #92400e; background: #fef3c7; padding: 10px 14px; border-radius: 8px; }
p.empty-note { font-size: 14px; color: #6b7280; }
footer.colophon { font-size: 13px; color: #6b7280; }
dl.kv { display: grid; grid-template-columns: max-content 1fr; gap: 4px 14px; margin: 0; }
dl.kv dt { color: #9ca3af; }
dl.kv dd { margin: 0; word-break: break-all; }
@media (max-width: 640px) {
  main.report { padding: 14px 10px 48px; }
  header.masthead, section.chapter, footer.colophon { padding: 16px 14px; }
  ol.verdicts { padding-left: 18px; }
}
@media print {
  body { background: #fff; }
  header.masthead, section.chapter, footer.colophon {
    border: 0; box-shadow: none; padding: 0 0 14px; margin-bottom: 8px;
  }
  section.chapter { break-inside: avoid; page-break-inside: avoid; }
  details.fold { background: transparent; }
}
"""


def to_html(report: ReadingReport, *, redacted: bool = True) -> str:
    """把报告渲染成**单文件** HTML。

    `redacted` 默认 True，理由同 `to_markdown`：导出是离开服务控制的动作。
    脱敏同样在这里之前一次性完成，渲染逻辑全程不必知道脱敏存在。
    """
    if redacted:
        report = report.redacted()

    summary = dict(report.chart_summary)
    eight = str(summary.get("eightCharacters") or "").strip()
    title = f"{_report_title(report)} · {eight}" if eight else _report_title(report)

    body: list[str] = []
    body += _html_masthead(report, summary, redacted=redacted)
    for index, section in enumerate(report.sections, start=1):
        body += _html_section(index, section)
    body += _html_disclaimer(report.disclaimer)
    body += _html_colophon(report, redacted=redacted)

    return "\n".join(
        [
            "<!DOCTYPE html>",
            '<html lang="zh-CN">',
            "<head>",
            '<meta charset="utf-8">',
            '<meta name="viewport" content="width=device-width, initial-scale=1">',
            f"<title>{_esc(title)}</title>",
            f"<style>{_HTML_STYLE}</style>",
            "</head>",
            "<body>",
            '<main class="report">',
            *body,
            "</main>",
            "</body>",
            "</html>",
            "",
        ]
    )


def _html_masthead(
    report: ReadingReport, summary: Mapping[str, Any], *, redacted: bool
) -> list[str]:
    headline: list[str] = []
    eight = summary.get("eightCharacters")
    if eight:
        headline.append(f"八字 <b>{_esc(eight)}</b>")
    day_master = summary.get("dayMaster")
    if day_master:
        element = summary.get("dayMasterElement") or "?"
        headline.append(f"日主 {_esc(day_master)}（{_esc(element)}）")
    strength = summary.get("dayMasterStrength")
    if isinstance(strength, Mapping) and strength.get("level"):
        # 只印档位（身弱／身旺），**不印评分** —— ADR-17a：版面不出现技术数据。
        # 那个分数是「三要法加权」的内部产物，新手读不懂，读过命理的人又不会
        # 采信别人的权重表；更要命的是它会跟正文"一个数字都没有"的样子自相矛盾。
        # 需要分数的机器消费方走 JSON：chartSummary.dayMasterStrength.score。
        headline.append(f"日主旺衰 {_esc(str(strength['level']))}")

    meta = [f"生成时间 {report.generated_at.strftime('%Y-%m-%d %H:%M')}"]
    if redacted:
        meta.append("已脱敏")

    lines = ['<header class="masthead">', f"<h1>{_esc(_report_title(report))}</h1>"]
    if headline:
        lines.append('<p class="headline">' + " ｜ ".join(headline) + "</p>")
    lines.append('<p class="meta">' + " ｜ ".join(_esc(part) for part in meta) + "</p>")
    if report.meta.cached:
        lines.append('<p class="notice">本报告来自缓存复用，未重新调用模型。</p>')
    unavailable = report.unavailable_sections
    if unavailable:
        names = "、".join(section.title for section in unavailable)
        lines.append(
            f'<p class="notice notice--warn">⚠️ 有 {len(unavailable)} 节未能生成：'
            f"{_esc(names)}</p>"
        )
    lines.append("</header>")
    return lines


def _html_section(index: int, section: SectionResult) -> list[str]:
    number = _CN_NUMBERS[index] if index < len(_CN_NUMBERS) else str(index)
    lines = [
        f'<section class="chapter" id="{_esc(section.key)}">',
        f'<h2><span class="ord">{_esc(number)}</span>{_esc(section.title)}</h2>',
    ]

    if section.status == SECTION_UNAVAILABLE:
        lines.append(f'<p class="empty">⚠️ 本节未能生成：{_esc(section.reason or "原因未知")}</p>')
        lines.append(
            '<p class="empty-note">本节所需的判断依赖未能满足，因此不提供任何替代性的占位内容'
            " —— 宁可如实告知缺口，也不让推测被误当成结论。</p>"
        )
        lines.append("</section>")
        return lines

    if section.summary:
        lines.append(f'<p class="takeaway">{_esc(section.summary)}</p>')

    if section.verdicts:
        lines.append('<ol class="verdicts">')
        for entry in section.verdicts:
            lines.append("<li>")
            lines.append(f'<p class="verdict">{_esc(entry.verdict)}</p>')
            if entry.because:
                lines.append(f'<p class="because">{_esc(entry.because)}</p>')
            if entry.counter:
                # 反证带标签而非仅靠缩进区分：它讲的是「什么时候不成立」，
                # 与理由是完全不同的话头，读者需要一眼看出这是边界条件。
                lines.append(
                    f'<p class="counter"><span class="tag">反证</span>{_esc(entry.counter)}</p>'
                )
            lines.append("</li>")
        lines.append("</ol>")

    if section.conclusion:
        lines.append(
            f'<p class="conclusion"><span class="tag">收尾</span>'
            f"{_esc(section.conclusion)}</p>"
        )

    if section.terms:
        lines.append('<details class="fold">')
        lines.append(f"<summary>术语说明（{len(section.terms)} 条）</summary>")
        lines.append("<dl>")
        for term in section.terms:
            lines.append(
                f"<dt>{_esc(term.term)}</dt><dd>{_esc(term.explain)}</dd>"
            )
        lines.append("</dl>")
        lines.append("</details>")

    if section.warnings:
        lines.append('<details class="fold fold--warn">')
        lines.append(f"<summary>质量提示（{len(section.warnings)} 条）</summary>")
        lines.append("<ul>")
        for warning in section.warnings:
            lines.append(f"<li>{_esc(warning)}</li>")
        lines.append("</ul>")
        lines.append("</details>")

    # 每节的成本与耗时：放在正文之后、以小字呈现。
    # "这一节花了 3 次调用"本身也是推导过程的一部分 ——
    # 反复重试过的章节，读者有权知道它的把握不如一次通过的。
    bits: list[str] = []
    if section.model is not None:
        bits.append(f"模型 {section.model.name}（{section.model.tier}）")
    if section.attempts:
        bits.append(f"{section.attempts} 次调用")
    if section.elapsed_ms:
        bits.append(f"{section.elapsed_ms / 1000:.1f}s")
    if section.conventions:
        names = "、".join(_convention_name(key) for key in section.conventions)
        bits.append(f"采用口径：{names}")
    if bits:
        lines.append('<p class="section-meta">' + " ｜ ".join(_esc(bit) for bit in bits) + "</p>")

    lines.append("</section>")
    return lines


def _html_disclaimer(disclaimer: Disclaimer) -> list[str]:
    lines = [
        '<section class="chapter">',
        "<h2>免责声明</h2>",
        f"<p>{_esc(disclaimer.text)}</p>",
    ]
    if disclaimer.conventions:
        lines.append('<details class="fold"><summary>本次采用的命理口径</summary><dl>')
        for raw in disclaimer.conventions:
            ref = dict(raw)
            name = ref.get("name") or ref.get("id") or ""
            summary = ref.get("summary") or ""
            lines.append(
                f"<dt>{_esc(name)} <code>{_esc(ref.get('id', ''))}</code></dt>"
                f"<dd>{_esc(summary)}"
            )
            alternatives = ref.get("alternatives") or []
            if alternatives:
                joined = "、".join(str(item) for item in alternatives)
                lines.append(f"<br>其它可选口径：{_esc(joined)}")
            lines.append("</dd>")
        lines.append("</dl></details>")
    lines.append("</section>")
    return lines


def _html_colophon(report: ReadingReport, *, redacted: bool) -> list[str]:
    meta = report.meta
    rows: list[tuple[str, str]] = [
        ("报告 ID", report.report_id),
        ("命盘指纹", report.chart_fingerprint[:16] + "…"),
        ("生成策略", meta.strategy),
        ("模型调用", f"{meta.llm_calls} 次"),
        ("token 用量", str(meta.total_tokens.total_tokens)),
        ("提示词版本", meta.prompt_version),
        ("口径版本", meta.convention_version),
    ]
    if meta.missing_facts:
        rows.append(("数据缺失", "、".join(meta.missing_facts)))
    if redacted:
        rows.append(("导出方式", "已按脱敏模式导出"))

    lines = ['<footer class="colophon">', '<dl class="kv">']
    for key, value in rows:
        lines.append(f"<dt>{_esc(key)}</dt><dd>{_esc(value)}</dd>")
    lines.append("</dl>")
    lines.append("</footer>")
    return lines


def _esc(value: object) -> str:
    """转义一切要插进 HTML 的文本。

    报告正文来自大模型，原样拼进 HTML 就等于把它的输出当标记语言执行。
    这是全流程唯一的 HTML 插值出口 —— 漏掉任意一处，就等于开了一个
    注入口，而注入口的后果不是"排版乱掉"，是"页面能执行别人的代码"。
    """
    return _html_escape(str(value), quote=True)


# --------------------------------------------------------------------------- #
# 分块渲染
# --------------------------------------------------------------------------- #

def _header(report: ReadingReport, *, redacted: bool) -> list[str]:
    summary = dict(report.chart_summary)
    parts = [
        f"八字：{summary.get('eightCharacters', '未知')}",
        f"日主：{summary.get('dayMaster', '?')}（{summary.get('dayMasterElement', '?')}）",
    ]
    strength = summary.get("dayMasterStrength")
    if isinstance(strength, Mapping) and strength.get("level"):
        # 同上：只印档位，不印评分（ADR-17a）。两个渲染器必须同口径 ——
        # 一边去掉一边留着，就会出现"HTML 干净、Markdown 带分数"的分叉。
        parts.append(f"日主旺衰：{strength['level']}")
    parts.append(f"生成时间：{report.generated_at.strftime('%Y-%m-%d %H:%M')}")
    if redacted:
        parts.append("已脱敏")

    lines = ["> " + " ｜ ".join(parts), ""]
    if report.meta.cached:
        lines.append("> 本报告来自缓存复用，未重新调用模型。")
        lines.append("")
    unavailable = report.unavailable_sections
    if unavailable:
        names = "、".join(s.title for s in unavailable)
        lines.append(f"> ⚠️ 有 {len(unavailable)} 节未能生成：{names}（详见各节说明）")
    return lines


def _section(index: int, section: SectionResult, report: ReadingReport) -> list[str]:
    number = _CN_NUMBERS[index] if index < len(_CN_NUMBERS) else str(index)
    lines = [f"## {number}、{section.title}", ""]

    if section.status == SECTION_UNAVAILABLE:
        lines.append(f"> ⚠️ 本节未能生成：{section.reason or '原因未知'}")
        lines.append("")
        lines.append("本节所需的判断依赖未能满足，因此不提供任何替代性的占位内容 ——")
        lines.append("宁可如实告知缺口，也不让推测被误当成结论。")
        return lines

    # 总断打头：读者先知道这一节要说什么。
    if section.summary:
        lines += [f"> {section.summary}", ""]

    # 正文就是「断语 + 理由」的成对排列。早先那版把「依据」与「推导」
    # 分成两段，读者要先看一遍技术数据、再看一遍同样内容的复述 ——
    # 合并之后，一条断语紧跟它的来由，这才是讲道理的顺序。
    # 反证（ADR-18）排在理由之后、带「反证」标签 —— 它换了个话头
    # （讲什么时候不成立），不标出来读者会以为理由还没说完。
    for entry in section.verdicts:
        lines.append(f"{entry.index}. **{entry.verdict}**")
        lines.append("")
        if entry.because:
            lines.append(_indent(entry.because))
            lines.append("")
        if entry.counter:
            lines.append(_indent(f"**反证**：{entry.counter}"))
            lines.append("")

    if section.conclusion:
        lines += ["", f"**收尾**：{section.conclusion}", ""]

    if section.conventions:
        names = "、".join(_convention_name(key) for key in section.conventions)
        lines += [f"> 本节采用口径：{names}", ""]

    if section.warnings:
        lines += ["### 质量提示", ""]
        lines += [f"- {warning}" for warning in section.warnings]
        lines.append("")

    if section.terms:
        lines += [
            "<details>",
            "<summary>术语说明</summary>",
            "",
        ]
        lines += [f"- **{t.term}**：{t.explain}" for t in section.terms]
        lines += ["", "</details>", ""]

    return lines


def _disclaimer(disclaimer: Disclaimer) -> list[str]:
    lines = ["## 免责声明", "", disclaimer.text, ""]
    if disclaimer.conventions:
        lines += [
            "<details>",
            "<summary>本次采用的命理口径</summary>",
            "",
        ]
        for raw in disclaimer.conventions:
            ref = dict(raw)
            name = ref.get("name") or ref.get("id") or ""
            summary = ref.get("summary") or ""
            alternatives = ref.get("alternatives") or []
            line = f"- **{name}**（`{ref.get('id', '')}`）：{summary}"
            if alternatives:
                line += f" ｜ 其它可选口径：{'、'.join(str(a) for a in alternatives)}"
            lines.append(line)
        lines += ["", "</details>"]
    return lines


def _footer(report: ReadingReport, *, redacted: bool) -> str:
    meta = report.meta
    parts = [
        f"报告 ID：`{report.report_id}`",
        f"命盘指纹：`{report.chart_fingerprint[:16]}…`",
        f"生成策略：{meta.strategy}",
        f"模型调用：{meta.llm_calls} 次",
        f"token 用量：{meta.total_tokens.total_tokens}",
        f"提示词版本：{meta.prompt_version}",
        f"口径版本：{meta.convention_version}",
    ]
    if meta.missing_facts:
        parts.append(f"数据缺失：{'、'.join(meta.missing_facts)}")
    if redacted:
        parts.append("已按脱敏模式导出")
    return " ｜ ".join(parts)


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #

def _convention_name(convention_id: str) -> str:
    ref = CONVENTIONS.get(convention_id)
    return ref.name if ref is not None else convention_id


def _indent(text: str, prefix: str = "   ") -> str:
    return "\n".join(prefix + line if line.strip() else "" for line in text.splitlines())
