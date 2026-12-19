"""第 6 节：大运流年概览。

按需求约定，本版大运流年**只做概览**，不做逐年深入解读 ——
专题性质的流年分析（哪一年适合做什么）留到后续版本。

因此本节的约束是"收着写"：讲清起运的节奏、大运整体的顺逆走势，
以及眼下正走的那一步运的性质，不逐运展开、不逐流年断吉凶。

大运的喜忌判断由推断引擎给出（按该运五行是否落在喜用方向），
模型只负责解释"为什么这步运是助力或消耗"，不重新判断。
"""

from __future__ import annotations

from typing import ClassVar

from .base import BaseSection, SectionContext

__all__ = ["LuckOverviewSection"]


class LuckOverviewSection(BaseSection):
    key: ClassVar[str] = "luck_overview"
    label: ClassVar[str] = "大运流年概览"
    order: ClassVar[int] = 60
    # 大运的喜忌判断完全依赖喜用神结论，必须排在用神之后
    prior_sections: ClassVar[tuple[str, ...]] = ("yong_shen",)

    goal: ClassVar[str] = (
        "说明起运时间与大运走向的整体节奏，只做概览式描述，不逐年展开"
    )

    fact_ids: ClassVar[tuple[str, ...]] = (
        "luck.start",
        "luck.cycles",
        "luck.annuals",
        "yongShen.favorable",
        "strength.dayMaster",
        "summary.dayMaster",
    )

    required_facts: ClassVar[tuple[str, ...]] = ()

    constraints: ClassVar[tuple[str, ...]] = (
        "**本节只做概览，不得逐年展开流年吉凶预测。**"
        "可以描述整体节奏与当前所处的大运阶段，不要对具体年份下判断。",
        "起运部分要说明顺行或逆行、以及起运的大致时点，"
        "让读者理解大运是从什么时候开始接管的。",
        "大运的喜忌由 facts 中的 verdict 字段给出（喜/忌/平），"
        "你只能解释它为什么是助力或消耗，不得自行改判。",
        "严禁使用「注定」「必然」这类宿命论表述；"
        "大运描述请用「倾向」「整体氛围」这类语言。",
        "若本节缺少大运数据，明确标注数据不足，不要凭日主与喜用神自行推演大运。",
    )

    terms_hint: ClassVar[tuple[str, ...]] = (
        "大运", "流年", "起运", "顺行", "逆行", "虚岁", "交运",
    )

    def extra_context(self, ctx: SectionContext) -> str:
        start = ctx.bundle.get("luck.start")
        cycles = ctx.bundle.get("luck.cycles")
        lines: list[str] = []

        if start is not None and isinstance(start.value, dict):
            lines.append(
                "起运：" + str(start.value.get("description") or "排盘结果未给出起运描述")
            )
        else:
            lines.append("起运信息缺失。")

        if cycles is not None and isinstance(cycles.value, dict):
            current = cycles.value.get("current")
            if isinstance(current, dict):
                lines.append(
                    f"当前大运：第 {current.get('index')} 步 {current.get('ganZhi')}"
                    f"（{current.get('tenGod') or '十神不明'}，{current.get('element')}），"
                    f"判为「{current.get('verdict')}」——{current.get('verdictNote')}"
                )
            upcoming = cycles.value.get("upcoming") or []
            if upcoming:
                lines.append(
                    "后续大运："
                    + "；".join(
                        f"{c.get('ganZhi')}（{c.get('verdict')}）"
                        for c in upcoming
                        if isinstance(c, dict)
                    )
                )
        else:
            lines.append("大运序列缺失，本节只能讲起运与整体说明。")

        lines.append("再次强调：只做概览，不逐年展开，不做吉凶断言。")
        return "\n".join(lines)
